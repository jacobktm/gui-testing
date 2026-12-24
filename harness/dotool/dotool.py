import subprocess
import sys
import time
import math

__all__ = [
    "brightness_down",
    "brightness_up",
    "click",
    "drag_and_drop",
    "key",
    "key_down",
    "key_up",
    "left_click",
    "middle_click",
    "mouse_down",
    "mouse_up",
    "mouseto",
    "normalize_key",
    "right_click",
    "send_keys",
    "type_text",
]

#: dotool speaks **evdev** key names, and a name that is not a physical key is refused with
#: "dotool: WARNING: impossible key for layout: ..." while doing nothing at all.  In dotoold-pipe mode
#: that stderr belongs to the daemon, so the harness never sees the refusal: the step is recorded as sent
#: and no key was pressed.  Measured (22.04, `~/ui_detect_eval/input_layer.py`) and re-measured on
#: 10.17.91.235 (26.04, run 20261223T170839Z-575caa, where this run happened to print the warning):
#: `key escape` does nothing, `key esc` works; `key plus` is rejected even though the string is in the
#: binary, because `+` is a shift position, not a key - characters belong to `type`, keys to `key`.
KEY_ALIASES = {
    "escape": "esc", "esc": "esc",
    "return": "enter", "enter": "enter",
    "printscreen": "print", "print": "print", "prtsc": "print",
    "control": "leftctrl", "ctrl": "leftctrl",
    "alt": "leftalt", "meta": "leftmeta", "super": "leftmeta", "shift": "leftshift",
    "up": "up", "down": "down", "left": "left", "right": "right",
}

#: Key names whose behaviour is known on the lab boxes.  A tripwire, not dotool's grammar: an unlisted
#: name still gets sent, but it is reported, because the alternative is a step that silently did nothing.
KNOWN_KEYS = {
    "esc", "enter", "tab", "space", "backspace", "delete", "print", "menu", "up", "down",
    "left", "right", "home", "end", "pageup", "pagedown", "leftmeta", "rightmeta", "leftctrl",
    "rightctrl", "leftalt", "rightalt", "leftshift", "rightshift", "f1", "f2", "f3", "f4", "f5",
    "f13", "minus", "equal", "comma", "period", "slash", "capslock",
    *(chr(code) for code in range(ord("a"), ord("z") + 1)),
    *(str(digit) for digit in range(10)),
}


def normalize_key(name: str) -> str:
    """One requested key name, as dotool will accept it, with any unknown name reported.

    Alias mapping is the fix; the report is the point.  Without it, `key("escape")` in a test reads as
    "Escape was pressed" while the compositor received nothing - which is exactly how a step can be
    recorded, reviewed and believed while never having happened.
    """
    lowered = (name or "").strip().lower()
    resolved = KEY_ALIASES.get(lowered, lowered)
    if resolved not in KNOWN_KEYS:
        print(f"[dotool] key name {name!r} is not in the measured table (sending {resolved!r} anyway): "
              f"a name dotool does not know is a silent no-op, so this step may have done nothing",
              file=sys.stderr, flush=True)
    return resolved


def _calculate_steps(
    start: tuple[float, float],
    end: tuple[float, float],
    width: int = 1920,
    height: int = 1080,
    step_px=4.0,
):
    start_x, start_y = start[0] * width, start[1] * height
    end_x, end_y = end[0] * width, end[1] * height
    distance = math.hypot(end_x - start_x, end_y - start_y)
    return max(1, math.ceil(distance / step_px))


def _ensure_process(dtproc=None):
    if dtproc is not None:
        return dtproc, False
    proc = subprocess.Popen(["dotool"], stdin=subprocess.PIPE, text=True)
    return proc, True


#: How long a dotool may take to exit after its stdin is closed.  dotool exits at EOF; if it
#: does not, it is stuck (a task blocked in the driver during a device change), and the only
#: useful move is to stop waiting on it.
DOTOOL_EXIT_TIMEOUT = 15.0


def _finish(proc, timeout=DOTOOL_EXIT_TIMEOUT):
    """Close stdin and reap dotool, killing it if it will not exit.

    Every dotool call ends here rather than at a bare ``proc.wait()``, because an unbounded
    wait inside a test harness is indistinguishable from a hung test.  Measured on a
    Pop!_OS 26.04 run: a dotool left over from a brightness step sat alive for 15 minutes
    with its stdin pipe open and its CPU time frozen at 0, while the pytest process sat in
    ``wait()`` behind it and the bundle recorded nothing.

    Returns the exit status, or None when the process had to be killed.
    """
    try:
        proc.stdin.close()
    except (BrokenPipeError, OSError, ValueError):
        pass
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:  # pragma: no cover - a process that will not die
            return None


def _dotool_send(commands: str, dtproc=None):
    proc, own = _ensure_process(dtproc)
    try:
        proc.stdin.write(commands)
        if not commands.endswith("\n"):
            proc.stdin.write("\n")
        proc.stdin.flush()
    finally:
        if own:
            _finish(proc)
    return proc


def send_keys(keys: str, dtproc=None):
    """Send a dotool script, with every key/keydown/keyup name put through `normalize_key` first."""
    if isinstance(keys, (list, tuple)):
        keys = "\n".join(keys)
    lines = []
    for line in str(keys).splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[0] in ("key", "keydown", "keyup"):
            lines.append(f"{parts[0]} {normalize_key(parts[1])}")
        else:
            lines.append(line)
    return _dotool_send("\n".join(lines), dtproc=dtproc)


def key_down(key: str, dtproc=None):
    return _dotool_send(f"keydown {normalize_key(key)}", dtproc=dtproc)


def key_up(key: str, dtproc=None):
    return _dotool_send(f"keyup {normalize_key(key)}", dtproc=dtproc)


def key(key: str, press: bool = True, dtproc=None):
    if press:
        return _dotool_send(f"key {normalize_key(key)}", dtproc=dtproc)
    return key_down(key, dtproc=dtproc)


def type_text(text: str, delay: float = 0.05, dtproc=None):
    proc, own = _ensure_process(dtproc)
    try:
        for char in text:
            if char == "\n":
                proc.stdin.write("key enter\n")
            elif char == "\t":
                proc.stdin.write("key tab\n")
            elif char == " ":
                proc.stdin.write("key space\n")
            else:
                proc.stdin.write(f"type {char}\n")
            proc.stdin.flush()
            if delay > 0:
                time.sleep(delay)
    finally:
        if own:
            _finish(proc)
    return proc


def drag_and_drop(
    start: tuple[float, float],
    paths: list[tuple[float, float]],
    width: int = 1920,
    height: int = 1080,
    dtproc=None,
):
    proc, own = _ensure_process(dtproc)
    try:
        mouseto(start, dtproc=proc, delay=0.5)
        mouse_down("left", dtproc=proc)
        time.sleep(0.5)

        path_start = start

        for path_end in paths:
            steps = _calculate_steps(path_start, path_end, width, height)

            for i in range(1, steps + 1):
                cx = path_start[0] + (path_end[0] - path_start[0]) * (i / steps)
                cy = path_start[1] + (path_end[1] - path_start[1]) * (i / steps)
                mouseto((cx, cy), dtproc=proc, delay=0.01)

            path_start = path_end

        time.sleep(0.05)
        mouse_up("left", dtproc=proc)
    finally:
        if own:
            _finish(proc)
    return proc


def mouseto(dest: tuple[float, float] = (0.0, 0.0), dtproc=None, delay: float = 0.05):
    proc, own = _ensure_process(dtproc)
    try:
        proc.stdin.write(f"mouseto {dest[0]} {dest[1]}\n")
        proc.stdin.flush()
        time.sleep(delay)
    finally:
        if own:
            _finish(proc)
    return proc


def wheel(amount: int = 1, dtproc=None, delay: float = 0.05):
    """Scroll the wheel by `amount` notches.  Positive scrolls up, negative scrolls down.

    Added 2026-12-24 because the harness had no wheel verb at all, which silently limited every page
    taller than its window to the part that happened to fit: the Panel page on 10.17.90.120 reads, at the
    top, `... Gap screen Extend panel edges to` - cut off mid-row at the bottom edge - and its opacity
    row is below that, so the opacity test reported "the row could not be read".  `dotool --help` on the
    installed 1.6 lists `wheel AMOUNT` and `hwheel AMOUNT`.  A wheel event goes to whatever is under the
    pointer, so the pointer has to be inside the scrollable area first: see
    `CosmicSettingsWorkflow.scroll`, which places it through the same output conversion a click uses.
    """
    proc, own = _ensure_process(dtproc)
    try:
        proc.stdin.write(f"wheel {int(amount)}\n")
        proc.stdin.flush()
        time.sleep(delay)
    finally:
        if own:
            _finish(proc)
    return proc


def click(button: str = "left", dtproc=None, delay: float = 0.05):
    proc, own = _ensure_process(dtproc)
    try:
        proc.stdin.write(f"click {button}\n")
        proc.stdin.flush()
        time.sleep(delay)
    finally:
        if own:
            _finish(proc)
    return proc


def left_click(dtproc=None, delay: float = 0.05):
    return click("left", dtproc=dtproc, delay=delay)


def right_click(dtproc=None, delay: float = 0.05):
    return click("right", dtproc=dtproc, delay=delay)


def middle_click(dtproc=None, delay: float = 0.05):
    return click("middle", dtproc=dtproc, delay=delay)


def mouse_down(button: str = "left", dtproc=None, delay: float = 0.05):
    proc, own = _ensure_process(dtproc)
    try:
        proc.stdin.write(f"buttondown {button}\n")
        proc.stdin.flush()
        time.sleep(delay)
    finally:
        if own:
            _finish(proc)
    return proc


def mouse_up(button: str = "left", dtproc=None, delay: float = 0.05):
    proc, own = _ensure_process(dtproc)
    try:
        proc.stdin.write(f"buttonup {button}\n")
        proc.stdin.flush()
        time.sleep(delay)
    finally:
        if own:
            _finish(proc)
    return proc


def brightness_up(dtproc=None, delay: float = 0.05):
    """Send a single brightnessup key press via dotool."""
    proc, own = _ensure_process(dtproc)
    try:
        proc.stdin.write("key brightnessup\n")
        proc.stdin.flush()
        time.sleep(delay)
    finally:
        if own:
            _finish(proc)
    return proc


def brightness_down(dtproc=None, delay: float = 0.05):
    """Send a single brightnessdown key press via dotool."""
    proc, own = _ensure_process(dtproc)
    try:
        proc.stdin.write("key brightnessdown\n")
        proc.stdin.flush()
        time.sleep(delay)
    finally:
        if own:
            _finish(proc)
    return proc
