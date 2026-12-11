# Checklist coverage

Every applicable item in the upstream test checklist
([`system76-power/TESTING.md`](https://github.com/pop-os/system76-power/blob/master/TESTING.md))
maps to exactly one test, and every test maps back to an item. This page is that
mapping, so a run report can be read as "here is what the checklist says, here is
the test that proved it, here is the evidence the test kept".

Collection count: **53 items** for `./pytest.sh system76-power`
(`tests/system76-power/`: 23 in `test_cli_full.py`, 24 in `test_gui_profile.py`,
5 in `test_brightness.py`, 1 in `test_perf_profile.py`).

## CLI checklist

| Checklist item | Test | Item id recorded in the bundle |
|---|---|---|
| Power profiles can be queried and set | `test_cli_full.py::test_power_profiles_can_be_queried_and_set` | `cli.power_profiles_can_be_queried_and_set` |
| Switchable graphics can be queried (`switchable` / `not switchable`) | `test_cli_full.py::test_laptop_switchable_graphics_can_be_queried` | `cli.laptop_switchable_graphics_can_be_queried` |
| Discrete graphics power state can be queried and set | `test_cli_full.py::test_graphics_power_query_set` | `cli.graphics_power` (guarded item - see [Testing Discrete GPU Power](graphics-power-off.md)) |
| Integrated → NVIDIA | `test_graphics_transition[integrated_to_nvidia]` | `cli.graphics_transition.integrated_to_nvidia` |
| Integrated → Hybrid | `test_graphics_transition[integrated_to_hybrid]` | `cli.graphics_transition.integrated_to_hybrid` |
| Integrated → Compute | `test_graphics_transition[integrated_to_compute]` | `cli.graphics_transition.integrated_to_compute` |
| NVIDIA → Integrated | `test_graphics_transition[nvidia_to_integrated]` | `cli.graphics_transition.nvidia_to_integrated` |
| NVIDIA → Hybrid | `test_graphics_transition[nvidia_to_hybrid]` | `cli.graphics_transition.nvidia_to_hybrid` |
| NVIDIA → Compute | `test_graphics_transition[nvidia_to_compute]` | `cli.graphics_transition.nvidia_to_compute` |
| Hybrid → Integrated | `test_graphics_transition[hybrid_to_integrated]` | `cli.graphics_transition.hybrid_to_integrated` |
| Hybrid → NVIDIA | `test_graphics_transition[hybrid_to_nvidia]` | `cli.graphics_transition.hybrid_to_nvidia` |
| Hybrid → Compute | `test_graphics_transition[hybrid_to_compute]` | `cli.graphics_transition.hybrid_to_compute` |
| Compute → Integrated | `test_graphics_transition[compute_to_integrated]` | `cli.graphics_transition.compute_to_integrated` |
| Compute → NVIDIA | `test_graphics_transition[compute_to_nvidia]` | `cli.graphics_transition.compute_to_nvidia` |
| Compute → Hybrid | `test_graphics_transition[compute_to_hybrid]` | `cli.graphics_transition.compute_to_hybrid` |

The twelve transitions are the edges of `GRAPHICS_CHAIN_ORDER`
(`workflows/system76_power/graphics_transitions.py`), a closed circuit in which
every directed pair appears exactly once. It is rotated at collection time to
start from the mode the machine is actually in, which is why the run needs no
priming transition and no extra reboot (see
[Reboot Handling](reboot-handling.md)). Every edge is therefore present in every
run, whichever mode the machine starts in.

## GNOME Shell checklist

| Checklist item | Test | Item id recorded in the bundle |
|---|---|---|
| Power profile can be switched, and the dots are correct | `test_gui_perf_profile_transition[…]` × 6 (every ordered pair of the three profiles, `PERF_PROFILE_CIRCUIT`) + `test_detect_power_profile`, `test_open_power_settings` | `gui.power_profile_transition.<src>_to_<tgt>`, `gui.power_profile_detect` |
| A power profile change from the CLI is reflected in the extension | `test_cli_profile_reflected[…]` × 6, aggregated by `test_cli_profile_reflected_in_extension` and `test_cli_profile_change_reflected_in_extension` | `cli.profile_reflected.<src>_to_<tgt>`, `cli.profile_reflected` |
| Switching to balanced with brightness maxed drops brightness to 50% | `test_brightness_balanced_max` | `brightness.balanced_max` |
| Switching to battery with brightness maxed drops brightness to 10% | `test_brightness_battery_max` | `brightness.battery_max` |
| Switching to balanced with brightness minimized leaves it alone | `test_brightness_balanced_min` | `brightness.balanced_min` |
| Restarting the daemon with a balanced default leaves brightness alone | `test_brightness_daemon_restart` | `brightness.daemon_restart` |
| After a reboot, brightness is what it was | `test_brightness_preserved_across_reboot` | `cli.brightness_restart` (the workflow's id, kept for continuity with earlier bundles) |
| Integrated → NVIDIA, GUI | `test_gui_graphics_transition[integrated_to_nvidia]` | `gui.graphics_transitions` |
| Integrated → Hybrid, GUI | `test_gui_graphics_transition[integrated_to_hybrid]` | `gui.graphics_transitions` |
| Integrated → Compute, GUI | `test_gui_graphics_transition[integrated_to_compute]` | `gui.graphics_transitions` |
| NVIDIA → Integrated, GUI | `test_gui_graphics_transition[nvidia_to_integrated]` | `gui.graphics_transitions` |
| NVIDIA → Hybrid, GUI | `test_gui_graphics_transition[nvidia_to_hybrid]` | `gui.graphics_transitions` |
| NVIDIA → Compute, GUI | `test_gui_graphics_transition[nvidia_to_compute]` | `gui.graphics_transitions` |
| Hybrid → Integrated, GUI | `test_gui_graphics_transition[hybrid_to_integrated]` | `gui.graphics_transitions` |
| Hybrid → NVIDIA, GUI | `test_gui_graphics_transition[hybrid_to_nvidia]` | `gui.graphics_transitions` |
| Hybrid → Compute, GUI | `test_gui_graphics_transition[hybrid_to_compute]` | `gui.graphics_transitions` |
| Compute → Integrated, GUI | `test_gui_graphics_transition[compute_to_integrated]` | `gui.graphics_transitions` |
| Compute → NVIDIA, GUI | `test_gui_graphics_transition[compute_to_nvidia]` | `gui.graphics_transitions` |
| Compute → Hybrid, GUI | `test_gui_graphics_transition[compute_to_hybrid]` | `gui.graphics_transitions` |
| A switchable-graphics change from the CLI is reflected in the extension | `test_cli_graphics_reflected_in_extension` + `test_detect_graphics_mode` | `cli.graphics_transition` (aggregate), `gui.graphics_mode_detect` |

The GUI transition tests drive the same phase machine as the CLI ones - the mode
is changed by clicking the panel instead of by `system76-power graphics <mode>`,
and both then verify visually - so the two sets cannot drift in what they claim
to have proven. On a non-switchable machine all 24 of them `skip` rather than
fail, which is what "not applicable" means in a run report.

How a skip should look in the bundle, and how to tell it from a check that
quietly verified nothing:

- `test_report.txt` has a `Skipped:` section naming the test and the reason
  (`not switchable graphics`, `no graphics-switching UI on this flavor`, ...);
- the item's entry is `[SKIPPED]`, not `[UNKNOWN]`;
- an item that is neither passed, failed, nor skipped is listed under
  `Evidence with no passing verdict behind it`, and that list - not the pass
  count - is what says whether a run proved the checklist or merely ran tests.

The capability gate is the flavor, not the hardware:
`PlatformFlavor.supports_graphics_switching()` is what these tests ask
(`tests/system76-power/test_gui_profile.py::_supports_graphics_ui`), so a flavor
whose desktop has no graphics-switching panel skips the same 24 items on
switchable hardware, and adding a release never means editing these tests.

## Tests that exist to make the others trustworthy

These do not correspond to a checklist item, and are the reason a green run means
what it says:

| Test | Item id | Why it is there |
|---|---|---|
| `test_screenshot_permission` | - | A run that cannot screenshot cannot verify anything; it fails first and loudly instead of letting every later GUI read quietly degrade |
| `test_check_brightness` | `brightness.get` | Sanity read of the backlight interface the brightness checklist items depend on |
| `test_get_perf_profile_returns_valid_profile` | `cli.power_profiles_can_be_queried_and_set` (shared with the CLI profile item) | Asserts a queried profile is always one of the three names, so a parse error cannot look like a pass |

## What the bundle holds for each item

For every item id above, `items/<item-id>/<phase>/` holds the command records
(exact argv, return code, stdout, stderr, duration, attempt number), every
screenshot that was shown to the vision model, the prompt text, the raw reply,
the model's element detection, and the active-element crop. `manifest.json` lists
each item with its status and the paths of that evidence; `test_report.txt` is the
human-readable version written at the end. `resume/pytest-output.log` is the
run's full output across every boot. See
[Testing Guide](testing.md#view-artifacts).
