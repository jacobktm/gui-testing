import json
import os
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

__all__ = [
    "System76Power",
    "GraphicsSwitchingUnsupported",
    "device_holders",
    "discrete_device_nodes",
    "discrete_gpu_state",
    "discrete_pci_addresses",
    "probe_switchable",
]


#: PCI vendor ids, used to tell the discrete GPU from the iGPU in sysfs.
NVIDIA_VENDOR = "0x10de"
INTEL_VENDOR = "0x8086"


def discrete_pci_addresses() -> list[str]:
    """PCI addresses of the discrete display device(s), read from sysfs.

    A display class of ``0x0302`` (3D controller) is always discrete; a ``0x0300``
    (VGA) device that is not the Intel iGPU is treated as discrete as well, which
    is what a muxed or nvidia-only install looks like.  Returns an empty list on
    machines sysfs will not describe.
    """
    out: list[str] = []
    base = Path("/sys/bus/pci/devices")
    try:
        devices = sorted(base.iterdir())
    except OSError:
        return out
    for device in devices:
        try:
            vendor = (device / "vendor").read_text(encoding="utf-8").strip().lower()
            klass = (device / "class").read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if not klass.startswith("0x03"):
            continue
        if klass.startswith("0x0302") or vendor != INTEL_VENDOR:
            out.append(device.name)
    return out


def discrete_device_nodes(addresses: list[str] | None = None) -> set[str]:
    """``/dev`` nodes belonging to the discrete GPU: its DRM cards plus nvidia's
    own character devices.

    Used to decide whether anything still holds the dGPU open, which is what
    makes powering it off dangerous.
    """
    nodes: set[str] = set()
    for address in discrete_pci_addresses() if addresses is None else addresses:
        drm = Path("/sys/bus/pci/devices") / address / "drm"
        try:
            for entry in drm.iterdir():
                name = entry.name.split("!")[0]  # e.g. card1-HDMI-A-1
                if name.startswith(("card", "renderD")):
                    nodes.add(f"/dev/dri/{name}")
        except OSError:
            pass
    for name in ("nvidiactl", "nvidia-uvm", "nvidia-uvm-tools"):
        if Path(f"/dev/{name}").exists():
            nodes.add(f"/dev/{name}")
    for index in range(8):
        path = Path(f"/dev/nvidia{index}")
        if path.exists():
            nodes.add(str(path))
    return nodes


def device_holders(nodes: set[str] | None = None) -> list[tuple[int, str]]:
    """Processes holding any of *nodes*, as ``(pid, comm)``.

    Unprivileged ``/proc`` scanning only sees processes this user may read, so
    the result is a floor, not a census - which is exactly how it is used: as a
    gate that refuses to unbind the driver while a display server still has it
    open.  Doing that anyway oopses nvidia-modeset and takes the machine down
    with interrupts disabled.
    """
    targets = discrete_device_nodes() if nodes is None else nodes
    if not targets:
        return []
    me = os.getpid()
    holders: list[tuple[int, str]] = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return []
    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid == me:
            continue
        try:
            comm = Path(f"/proc/{entry}/comm").read_text(encoding="utf-8").strip()
            fds = os.listdir(f"/proc/{entry}/fd")
        except OSError:
            continue  # unreadable (another user) or already exited
        for fd in fds:
            try:
                target = os.readlink(f"/proc/{entry}/fd/{fd}")
            except OSError:
                continue
            if target in targets:
                holders.append((pid, comm or entry))
                break
    return holders


#: sysfs attributes worth capturing when a dGPU power toggle misbehaves.  The
#: bind state and runtime-PM state together say whether "power off" means
#: "unbound", "in D3cold" or "nothing happened", which is the question a failed
#: toggle has to answer before anything can be concluded from the red row.
_GPU_SYSFS_ATTRS = ("vendor", "device", "class", "power_state", "d3cold_allowed")

#: NVIDIA driver modules whose refcount says whether the driver can be torn
#: down at all.
_NVIDIA_MODULES = ("nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm")


def discrete_gpu_state() -> dict:
    """What sysfs says about the discrete GPU right now, JSON-friendly.

    A graphics-power failure is a kernel-side question, and the harness sees
    only the CLI's silence: ``system76-power graphics power off`` unbinds the
    PCI function and removes the device, so a hung or silently ineffective
    toggle leaves nothing in the client's output to explain itself. This is the
    part that can be recorded unprivileged, taken before and after the attempt
    so the difference is visible: whether the function is still bound to a
    driver, what runtime PM thinks, and how many references the NVIDIA modules
    are holding.
    """
    devices: list[dict] = []
    for address in discrete_pci_addresses():
        base = Path("/sys/bus/pci/devices") / address
        entry: dict = {"address": address}
        for attr in _GPU_SYSFS_ATTRS:
            try:
                entry[attr] = (base / attr).read_text(encoding="utf-8").strip()
            except OSError:
                entry[attr] = None
        try:
            entry["power_control"] = (base / "power" / "control").read_text(encoding="utf-8").strip()
        except OSError:
            entry["power_control"] = None
        try:
            entry["driver"] = Path(os.readlink(base / "driver")).name
        except OSError:
            entry["driver"] = None
        devices.append(entry)

    modules: dict = {}
    for module in _NVIDIA_MODULES:
        try:
            modules[module] = int(
                Path(f"/sys/module/{module}/refcnt").read_text(encoding="utf-8").strip()
            )
        except (OSError, ValueError):
            modules[module] = None

    config: dict = {}
    for path in ("/etc/prime-discrete", "/etc/modprobe.d/system76-power.conf"):
        try:
            config[path] = Path(path).read_text(encoding="utf-8").strip()
        except OSError:
            config[path] = None

    try:
        nvidia_options = [
            token for token in Path("/proc/cmdline").read_text(encoding="utf-8").split()
            if "nvidia" in token
        ]
    except OSError:
        nvidia_options = []

    return {
        "devices": devices,
        "modules": modules,
        "config": config,
        "kernel_cmdline_nvidia": nvidia_options,
    }


def power_daemon_state(timeout: float = 10.0) -> dict:
    """What systemd says about ``com.system76.PowerDaemon``, JSON-friendly.

    A failed graphics-power toggle is not only a kernel question: the daemon
    itself can end up wedged, and then the silence moves up a level - every
    ``system76-power`` call blocks, including the ones the harness needs to
    report the problem.  Observed on the COSMIC box on 2026-12-14: after
    ``graphics power off`` timed out, the unit sat in ``deactivating`` with the
    dGPU unbound (``driver: null``) but still in ``D0``, and only a boot cleared
    it.  Nothing in the bundle said so, because the restart the harness attempted
    discarded its result.

    Unprivileged: ``systemctl show`` needs no root.  Never raises - a state that
    cannot be read is itself worth recording.
    """
    try:
        result = subprocess.run(
            [
                "systemctl", "show", "com.system76.PowerDaemon.service",
                "-p", "ActiveState", "-p", "SubState", "-p", "UnitFileState",
                "-p", "Result", "-p", "NRestarts", "-p", "MainPID",
            ],
            capture_output=True, text=True, timeout=timeout,
        )
        state = {
            line.split("=", 1)[0]: line.split("=", 1)[1]
            for line in (result.stdout or "").splitlines()
            if "=" in line
        }
        if not state:
            state = {"ActiveState": "unknown", "stderr": (result.stderr or "").strip()[:200]}
        return state
    except Exception as exc:  # noqa: BLE001 - diagnostics must not create failures
        return {"ActiveState": "unknown", "error": f"{type(exc).__name__}: {exc}"}


#: Units worth naming when something is stuck: the daemon, the harness's own display-manager
#: restore, and the greeter that a graphics transition stops.
JOB_QUEUE_UNITS = (
    "com.system76.PowerDaemon.service",
    "gui-testing-dm-restore.service",
    "cosmic-greeter.service",
    "gdm.service",
    "gpu-manager.service",
)


def systemd_job_queue(units=JOB_QUEUE_UNITS, timeout: float = 10.0) -> list:
    """What systemd admits it is still working on, for the units a run cares about.

    A restart that times out does not leave "the service is not running"; it leaves a
    **pending job**, and no unit property shows that.  Measured on Pop!_OS 26.04 after a
    ``systemctl restart`` of the power daemon timed out:

    ```
    13553 com.system76.PowerDaemon.service   start   running
    14498 gui-testing-dm-restore.service     start   running
    14652 cosmic-greeter.service             start   waiting
    14808 gpu-manager.service                start   running
    ```

    which is the difference between a slow test and a run that has quietly lost the desktop:
    the harness's own restore unit and the greeter were queued behind the daemon, the
    greeter had already been stopped, and every ``system76-power`` poll kept returning in
    seconds against a unit with a job outstanding.  One line in the bundle would have named
    it.  Unprivileged (``systemctl list-jobs`` needs no root) and never raises.
    """
    try:
        result = subprocess.run(
            ["systemctl", "list-jobs", "--no-legend", "--no-pager"],
            capture_output=True, text=True, timeout=timeout,
        )
        rows = []
        for line in (result.stdout or "").splitlines():
            fields = line.split()
            if len(fields) < 4:
                continue
            job_id, unit, job_type, state = fields[0], fields[1], fields[2], fields[3]
            if unit in units:
                rows.append({"job": job_id, "unit": unit, "type": job_type, "state": state})
        return rows
    except Exception:  # noqa: BLE001 - diagnostics must not create failures
        return []


class GraphicsSwitchingUnsupported(RuntimeError):
    """The CLI reports graphics switching is unavailable on this system.

    ``system76-power graphics switchable`` exits non-zero when the OS does
    not provide graphics switching (COSMIC-era installs) or the device lacks
    an iGPU+dGPU pair (desktops).  The refusal carries the CLI's message, so
    callers can assert on it.  Gating code that treats availability as data
    should use :func:`probe_switchable` instead of letting this propagate.
    """


class System76Power:
    perf_profiles = ['performance', 'balanced', 'battery']

    graphics_modes = ['nvidia', 'integrated', 'hybrid', 'compute']

    def __init__(
        self,
        test_id: str | None = None,
        item_id: str | None = None,
        phase: str = "action",
        log_dir: str | Path | None = None,
        log_path: str | Path | None = None,
        context: dict | None = None,
        artifacts=None,
    ):
        self.test_id = test_id
        self.item_id = item_id
        self.phase = phase
        self.context = context or {}
        self.artifacts = artifacts
        self.log_path = self._resolve_log_path(log_dir, log_path)

        # State is never cached: every get/set calls system76-power directly.

    def _resolve_log_path(self, log_dir: str | Path | None, log_path: str | Path | None) -> Path | None:
        if log_path is not None:
            path = Path(log_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            return path
        if log_dir is not None:
            log_dir = Path(log_dir)
            log_dir.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            name_parts = []
            if self.item_id:
                name_parts.append(self.item_id)
            if self.test_id:
                name_parts.append(self.test_id)
            name_parts.append(timestamp)
            name = '-'.join(p.replace('/', '_') for p in name_parts) if name_parts else f'system76-power-{timestamp}'
            return log_dir / f'{name}.jsonl'
        return None

    def _log(self, event: dict) -> None:
        record = {
            'timestamp': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
            'test_id': self.test_id,
            'item_id': self.item_id,
            'phase': self.phase,
            **self.context,
            **event,
        }
        if self.log_path is not None:
            try:
                with open(self.log_path, 'a', encoding='utf-8') as f:
                    f.write(json.dumps(record, ensure_ascii=False) + '\n')
            except Exception:
                pass
        if self.artifacts is not None and self.item_id:
            try:
                payload = {
                    'handler': 'system76_power',
                    **record,
                }
                step = event.get('type')
                self.artifacts.save_detection(self.item_id, self.phase, payload, step=step)
            except Exception:
                pass

    def _run(self, cmd: list[str], check: bool = False, timeout: float | None = 120.0, retries: int = 2):
        """Run a command with retry on timeout.

        Uses Popen with start_new_session=True so the child gets its own
        process group.  On timeout the entire group is killed to avoid
        orphaned grandchildren holding pipes open.
        """
        last_exc = None
        for attempt in range(retries + 1):
            started = time.time()
            proc = None
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                    close_fds=True,
                )
                try:
                    stdout, stderr = proc.communicate(timeout=timeout)
                except subprocess.TimeoutExpired:
                    # Kill the entire process group. Never kill our own process group.
                    try:
                        child_pgid = os.getpgid(proc.pid)
                        my_pgid = os.getpgid(0)
                        if child_pgid != my_pgid and child_pgid != os.getsid(0):
                            try:
                                os.killpg(child_pgid, signal.SIGKILL)
                            except (OSError, ProcessLookupError):
                                pass
                        else:
                            try:
                                proc.kill()
                            except (OSError, ProcessLookupError):
                                pass
                    except (OSError, ProcessLookupError):
                        try:
                            proc.kill()
                        except (OSError, ProcessLookupError):
                            pass
                    try:
                        stdout, stderr = proc.communicate(timeout=5)
                    except Exception:
                        stdout, stderr = b'', b''
                    raise

                ended = time.time()
                record = {
                    'command': cmd,
                    'returncode': proc.returncode,
                    'stdout': stdout.decode(encoding='utf-8', errors='replace'),
                    'stderr': stderr.decode(encoding='utf-8', errors='replace'),
                    'duration': ended - started,
                    'attempt': attempt,
                }
                self._log({'type': 'command', **record})
                if check and proc.returncode != 0:
                    raise subprocess.CalledProcessError(proc.returncode, cmd, stdout, stderr)
                return record

            except subprocess.TimeoutExpired as e:
                ended = time.time()
                last_exc = e
                record = {
                    'command': cmd,
                    'returncode': None,
                    'stdout': (e.stdout or b'').decode(encoding='utf-8', errors='replace') if e.stdout else '',
                    'stderr': (e.stderr or b'').decode(encoding='utf-8', errors='replace') if e.stderr else '',
                    'duration': ended - started,
                    'timeout': timeout,
                    'attempt': attempt,
                }
                self._log({'type': 'command_timeout', **record})
                if attempt < retries:
                    time.sleep(5 * (attempt + 1))
            except subprocess.CalledProcessError as e:
                ended = time.time()
                record = {
                    'command': cmd,
                    'returncode': e.returncode,
                    'stdout': e.stdout.decode(encoding='utf-8', errors='replace') if e.stdout else '',
                    'stderr': e.stderr.decode(encoding='utf-8', errors='replace') if e.stderr else '',
                    'duration': ended - started,
                    'attempt': attempt,
                }
                self._log({'type': 'command_failed', **record})
                if check:
                    raise
                return record
            finally:
                if proc is not None:
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        try:
                            proc.kill()
                            proc.wait()
                        except (OSError, ProcessLookupError):
                            pass
        # All retries exhausted.
        if last_exc is None:
            raise RuntimeError(f"command failed without an exception: {cmd}")
        raise last_exc

    def switchable(self):
        """Return ``'switchable'``/``'not switchable'``, or raise.

        Raises :class:`GraphicsSwitchingUnsupported` when the CLI refuses the
        graphics subcommands.  (The old implementation string-guessed the
        stderr and leaked the raw message into the *result* when its
        heuristic missed, which made the membership assertion in the probe
        test fail on every non-switchable run log.)
        """
        result = self._run(['system76-power', 'graphics', 'switchable'], check=False, timeout=60.0)
        print(f"  [switchable] rc={result.get('returncode')} stdout={result.get('stdout', '').strip()!r} stderr={result.get('stderr', '').strip()!r}", flush=True)
        stdout = (result.get('stdout') or '').strip()
        stderr = (result.get('stderr') or '').strip()
        if stdout in ('switchable', 'not switchable'):
            return stdout
        message = stdout or stderr or f"exit code {result.get('returncode')!r}"
        self._log({'type': 'switchable_unsupported', 'stdout': stdout, 'stderr': stderr})
        raise GraphicsSwitchingUnsupported(f"graphics switching unavailable: {message}")

    def switch_perf_profile(self, profile=None):
        if not profile:
            current = self.get_perf_profile()
            if not current or current not in self.perf_profiles:
                return False
            idx = self.perf_profiles.index(current)
            profile = self.perf_profiles[(idx + 1) % len(self.perf_profiles)]
        result = self._run(['system76-power', 'profile', profile], check=False, timeout=60.0)
        time.sleep(1)
        if result['returncode'] == 0:
            self._log({'type': 'perf_profile_switched', 'profile': profile})
            return True
        else:
            self._log({'type': 'perf_profile_switch_failed', 'profile': profile, 'stderr': result.get('stderr')})
            return False

    def get_perf_profile(self):
        result = self._run(['system76-power', 'profile'], check=False, timeout=30.0)
        if result['returncode'] == 0:
            try:
                output = result['stdout'].split('\n')[0]
                if ': ' in output:
                    return output.split(': ')[1].strip().lower()
                elif output.strip():
                    return output.strip().lower()
            except Exception:
                pass
        return None

    def get_graphics_mode(self):
        result = self._run(['system76-power', 'graphics'], check=False, timeout=120.0)
        raw = (result.get('stdout') or '').strip()
        rc = result.get('returncode')
        print(f"  [get_graphics_mode] rc={rc} raw={raw!r}", flush=True)
        if rc == 0 and raw:
            try:
                mode = raw.split('\n')[0].strip()
                print(f"  [get_graphics_mode] parsed mode={mode!r}", flush=True)
                return mode
            except Exception as e:
                print(f"  [get_graphics_mode] parse error: {e}", flush=True)
        return None

    def switch_graphics_mode(self, mode=None):
        if not mode:
            current = self.get_graphics_mode()
            if not current or current not in self.graphics_modes:
                return
            idx = self.graphics_modes.index(current)
            mode = self.graphics_modes[(idx + 1) % len(self.graphics_modes)]
        result = self._run(['system76-power', 'graphics', mode], check=False, timeout=300.0)
        raw_out = (result.get('stdout') or '').strip()
        raw_err = (result.get('stderr') or '').strip()
        rc = result.get('returncode')
        print(f"  [switch_graphics_mode({mode})] rc={rc} stdout={raw_out!r} stderr={raw_err!r}", flush=True)
        time.sleep(1)
        if result['returncode'] == 0:
            self._log({'type': 'graphics_mode_switched', 'mode': mode})
            return True
        else:
            self._log({'type': 'graphics_mode_switch_failed', 'mode': mode, 'stderr': result.get('stderr')})
            return False

    def get_graphics_power(self):
        try:
            result = self._run(['system76-power', 'graphics', 'power'], check=False, timeout=60.0)
            if result.get('returncode') == 0 and result.get('stdout', '').strip():
                try:
                    return result['stdout'].strip().lower()
                except Exception:
                    pass
            # Check stderr for common patterns
            stderr = (result.get('stderr') or '').lower()
            if 'no devices found' in stderr or 'powered off' in stderr or 'discrete' in stderr:
                # Try to parse from stderr
                if 'off' in stderr:
                    return 'off'
                if 'on' in stderr:
                    return 'on'
        except Exception as e:
            self._log({'type': 'graphics_power_get_error', 'error': str(e)})
        return None

    def _restart_power_daemon(self):
        """Restart PowerDaemon through the whitelisted sudoers rule.

        Deliberately does NOT ``pkill -f system76-power``.  A full-command-line
        match hits this process too: the run that started the tests is
        ``pytest ... tests/system76-power``, so the old pkill SIGKILLed the
        harness itself (resume unit exit status 137, observed 2026-12-09) while
        trying to clean up after this very call.  A hung *client* is already
        handled by :meth:`_run`, which SIGKILLs the child's own process group on
        timeout.

        The attempt and its outcome are logged.  Discarding them made a wedged
        daemon unattributable: on 2026-12-14 the harness restarted the daemon
        after a graphics-power timeout, the unit stayed wedged, the machine
        needed a boot, and the bundle showed a failure with no sign that a
        recovery had even been attempted.  Recording ``restarted`` plus the unit
        state afterwards separates "the product did not recover" from "the
        harness never tried".
        """
        before = power_daemon_state()
        outcome = {"attempt": "systemctl restart com.system76.PowerDaemon.service", "before": before}
        try:
            result = subprocess.run(
                ['sudo', '-n', 'systemctl', 'restart', 'com.system76.PowerDaemon.service'],
                check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30,
            )
            outcome["returncode"] = result.returncode
            if result.stderr:
                outcome["stderr"] = result.stderr.strip()[:300]
        except Exception as exc:  # noqa: BLE001 - a failed restart is evidence, not a crash
            outcome["error"] = f"{type(exc).__name__}: {exc}"
        import time

        time.sleep(3)
        outcome["after"] = power_daemon_state()
        outcome["recovered"] = outcome["after"].get("ActiveState") == "active"
        if not outcome["recovered"]:
            # A restart that timed out usually leaves a *queued job* rather than a stopped
            # unit, and the queue is what takes the desktop away: on Pop!_OS 26.04 the
            # harness's own gui-testing-dm-restore.service and cosmic-greeter were both
            # behind the wedged daemon.  Naming that in the bundle is what distinguishes "the
            # daemon is slow" from "this run has lost the surface every later GUI item needs",
            # and the second answer is a reboot, not another poll.
            outcome["job_queue"] = systemd_job_queue()
            if outcome["job_queue"]:
                outcome["recovery_hint"] = (
                    "systemd has jobs queued behind com.system76.PowerDaemon; further polls "
                    "cannot settle. Reboot and let the resume unit continue the run."
                )
        self._log({"type": "power_daemon_restart", **outcome})
        return outcome

    def set_graphics_power(self, state=None):
        if state not in ('on', 'off'):
            return
        try:
            from harness.cleanup import register_cleanup
            if not getattr(self, '_graphics_power_cleanup_registered', False):
                self._graphics_power_cleanup_registered = True
                register_cleanup(self._restart_power_daemon)
        except Exception:
            pass
        try:
            # One attempt, short timeout: if the daemon does not answer a
            # power toggle quickly it is wedged (its device removal can hang in
            # the driver), and re-issuing the same D-Bus call only burns the
            # whole timeout budget - 300s x 3 retries once cost 15 minutes of a
            # run against a daemon that was already dead.
            result = self._run(
                ['system76-power', 'graphics', 'power', state],
                check=False, timeout=45.0, retries=0,
            )
            if result.get('returncode') == 0:
                self._log({'type': 'graphics_power_set', 'state': state})
            else:
                self._log({'type': 'graphics_power_set_failed', 'state': state, 'stderr': result.get('stderr')})
        except subprocess.TimeoutExpired:
            self._log({'type': 'graphics_power_set_timeout', 'state': state})
            self._restart_power_daemon()
            raise
        except Exception as e:
            self._log({'type': 'graphics_power_set_error', 'state': str(state), 'error': str(e)})
            raise

    def restart_daemon(self) -> bool:
        """Restart the system76-power daemon.

        Tries passwordless sudo first (works when pytest.sh sets up the
        sudoers rule), then falls back to interactive sudo.
        """
        # Try passwordless first.
        result = self._run(
            ["sudo", "-n", "systemctl", "restart", "com.system76.PowerDaemon.service"],
            check=False,
        )
        if result.get("returncode") == 0:
            return True
        # Fall back to interactive sudo.
        result = self._run(
            ["sudo", "systemctl", "restart", "com.system76.PowerDaemon.service"],
            check=False,
        )
        return result.get("returncode") == 0


def probe_switchable(handler: System76Power) -> str:
    """Never-raising capability probe: ``'switchable'`` or ``'not switchable'``.

    Skip-gating call sites (transition tests, detection tests, the shared
    mixin) treat graphics-switching *availability* as data, not as a
    failure, so the typed :class:`GraphicsSwitchingUnsupported` from
    :meth:`System76Power.switchable` is mapped to ``'not switchable'`` here.
    Unexpected errors (e.g. timeouts) still propagate — those are real
    problems, not capability statements.  Use ``switchable()`` directly when
    the caller wants to assert on the refusal message.
    """
    try:
        result = handler.switchable()
    except GraphicsSwitchingUnsupported:
        return "not switchable"
    return result if result in ("switchable", "not switchable") else "not switchable"
