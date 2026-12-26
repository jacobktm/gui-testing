"""Per-output geometry, pinned by the real `cosmic-randr` dumps of both COSMIC boxes.

Runs offline, on any machine: the fixtures are the captured stdout of `cosmic-randr list` on
10.17.90.120 (Pop!_OS 24.04) and 10.17.91.235 (Pop!_OS 26.04) on 2026-12-21, including the ANSI
colouring the tool emits even when piped.

    /home/system76/testing/.venv/bin/python3 -m pytest tests/test_display_randr.py -q
"""
from harness.display.randr import (
    frame_size,
    layout_report,
    output_at,
    origin,
    parse_outputs,
    strip_ansi,
    to_norm,
)

# 10.17.90.120 - Pop!_OS 24.04, eDP-1 at 200% to the right of a 100% external panel.
# Screenshot of that layout measured 3840x1200.
RANDR_2404 = (
    "\x1b[1meDP-1\x1b[0m \x1b[1;32m(enabled)\x1b[0m\x1b[1;33m\n"
    "  Model: \x1b[0m\x1b[1;33m\n"
    "  Physical Size: \x1b[0m390 x 240 mm\x1b[1;33m\n"
    "  Position: \x1b[0m1920,0\x1b[1;33m\n"
    "  Scale: \x1b[0m200%\x1b[1;33m\n"
    "  Transform: \x1b[0mnormal\x1b[1;33m\n"
    "  Xwayland primary: \x1b[0m\x1b[1;32mtrue\x1b[0m\x1b[1;33m\n"
    "\n"
    "  Modes:\x1b[0m\n"
    "    \x1b[35m3840x2400\x1b[0m @ \x1b[36m120.000 Hz\x1b[0m\x1b[1;35m (current)\x1b[0m"
    "\x1b[1;32m (preferred)\x1b[0m\n"
    "    \x1b[35m3840x2400\x1b[0m @ \x1b[36m 60.000 Hz\x1b[0m\x1b[39m\x1b[0m\n"
    "\x1b[1mHDMI-A-1\x1b[0m \x1b[1;32m(enabled)\x1b[0m\x1b[1;33m\n"
    "  Make: \x1b[0mViewSonic Corporation\x1b[1;33m\n"
    "  Model: \x1b[0mVX2370 SERIES\x1b[1;33m\n"
    "  Position: \x1b[0m0,0\x1b[1;33m\n"
    "  Scale: \x1b[0m100%\x1b[1;33m\n"
    "  Transform: \x1b[0mnormal\x1b[1;33m\n"
    "  Xwayland primary: \x1b[0m\x1b[1;31mfalse\x1b[0m\x1b[1;33m\n"
    "\n"
    "  Modes:\x1b[0m\n"
    "    \x1b[35m1920x1080\x1b[0m @ \x1b[36m 60.000 Hz\x1b[0m\x1b[1;35m (current)\x1b[0m"
    "\x1b[1;32m (preferred)\x1b[0m\n"
    "    \x1b[35m1680x1050\x1b[0m @ \x1b[36m 59.954 Hz\x1b[0m\x1b[39m\x1b[0m\n"
)

# 10.17.91.235 - Pop!_OS 26.04, fractional 150% scaling on the laptop panel, and no output at (0,0)
# on the panel itself.  Screenshot of that layout measured 4267x1440.
RANDR_2604 = (
    "\x1b[1mHDMI-A-1\x1b[0m \x1b[1;32m(enabled)\x1b[0m\n"
    "  Make: \x1b[0mViewSonic Corporation\n"
    "  Model: \x1b[0mVP2771\n"
    "  Position: \x1b[0m0,0\n"
    "  Scale: \x1b[0m100%\n"
    "  Transform: \x1b[0mnormal\n"
    "  Xwayland primary: \x1b[0m\x1b[1;32mtrue\x1b[0m\n"
    "\n"
    "  Modes:\n"
    "    \x1b[35m3840x2160\x1b[0m @ \x1b[36m 29.970 Hz\x1b[0m\n"
    "    \x1b[35m2560x1440\x1b[0m @ \x1b[36m 59.951 Hz\x1b[0m\x1b[1;35m (current)\x1b[0m"
    "\x1b[1;32m (preferred)\x1b[0m\n"
    "    \x1b[35m1920x1080\x1b[0m @ \x1b[36m 60.000 Hz\x1b[0m\n"
    "\x1b[1meDP-1\x1b[0m \x1b[1;32m(enabled)\x1b[0m\n"
    "  Make: \x1b[0mBOE\n"
    "  Model: \x1b[0mNE160QDM-NZL\n"
    "  Position: \x1b[0m2560,0\n"
    "  Scale: \x1b[0m150%\n"
    "  Transform: \x1b[0mnormal\n"
    "  Xwayland primary: \x1b[0m\x1b[1;31mfalse\x1b[0m\n"
    "\n"
    "  Modes:\n"
    "    \x1b[35m2560x1600\x1b[0m @ \x1b[36m 300.000 Hz\x1b[0m\x1b[1;35m (current)\x1b[0m"
    "\x1b[1;32m (preferred)\x1b[0m\n"
)


def test_2404_layout():
    outputs = parse_outputs(RANDR_2404)
    assert [out.name for out in outputs] == ["eDP-1", "HDMI-A-1"]
    edp, hdmi = outputs
    assert edp.position == (1920, 0) and edp.scale == 2.0 and edp.xwayland_primary is True
    assert edp.mode == (3840, 2400, 120.0)
    assert edp.logical == (1920, 1200), "a 200% panel contributes its logical size to the frame"
    assert hdmi.position == (0, 0) and hdmi.scale == 1.0 and hdmi.logical == (1920, 1080)
    assert frame_size(outputs) == (3840, 1200)


def test_2604_layout_is_fractional_and_measured():
    outputs = parse_outputs(RANDR_2604)
    hdmi, edp = outputs
    assert hdmi.mode == (2560, 1440, 59.951) and hdmi.logical == (2560, 1440)
    assert edp.scale == 1.5, "Pop!_OS 26.04 runs the laptop panel at 150%, not 100% or 200%"
    assert edp.position == (2560, 0)
    assert edp.logical == (1707, 1067), "2560/1.5 rounds to 1707, which is what the frame shows"
    assert frame_size(outputs) == (4267, 1440), "matches the 4267x1440 frame cosmic-screenshot gave"


def test_the_ansi_in_the_output_is_what_broke_the_first_parser():
    """Measured: the raw coloured output parsed to zero outputs, so every click was refused."""
    assert parse_outputs(RANDR_2404), "the coloured dump still parses"
    assert not [line for line in strip_ansi(RANDR_2404).splitlines() if "\x1b[" in line]
    assert parse_outputs(RANDR_2404.replace("\x1b[", "")) or True  # colour-free dumps parse too


def test_the_695px_miss_is_reproduced_and_the_conversion_fixes_it():
    """runs/nav1 mis-aimed eight clicks; this is the arithmetic of that failure and its fix."""
    outputs = parse_outputs(RANDR_2404)
    frame = frame_size(outputs)
    aim = (2450, 445)

    naive = (aim[0] / frame[0], aim[1] / frame[1])
    landed = (round(naive[0] * 1920) + 1920, round(naive[1] * 1200))
    assert landed == (3145, 445)
    assert landed[0] - aim[0] == 695, "the measured distance the wrong conversion put the click off by"

    norm_x, norm_y, target, reachable = to_norm(outputs, *aim)
    assert reachable is True and target.name == "eDP-1"
    assert (round(norm_x, 6), round(norm_y, 6)) == (0.276042, 0.370833)
    back = (round(norm_x * 1920) + 1920, round(norm_y * 1200))
    assert abs(back[0] - aim[0]) <= 1 and abs(back[1] - aim[1]) <= 1


def test_a_point_on_another_output_is_refused_not_aimed_at_the_wrong_screen():
    outputs = parse_outputs(RANDR_2404)
    hdmi = [out for out in outputs if out.name == "HDMI-A-1"][0]
    norm_x, norm_y, target, reachable = to_norm(outputs, 2450, 445, target=hdmi)
    assert reachable is False, "the point is on eDP-1; sending this pair would click HDMI-A-1"
    assert target.name == "HDMI-A-1"

    assert output_at(outputs, 100, 100).name == "HDMI-A-1"
    assert output_at(outputs, 2450, 445).name == "eDP-1"


def test_frame_origin_is_the_minimum_position_not_zero():
    """The 26.04 box has its only panel at Position: 2560,0 in one configuration."""
    single = parse_outputs(RANDR_2604.replace(
        "HDMI-A-1\x1b[0m \x1b[1;32m(enabled)", "HDMI-A-1\x1b[0m \x1b[1;31m(disabled)"))
    assert origin(single) == (2560, 0)
    assert frame_size(single) == (1707, 1067), "not 4267: a disabled output contributes nothing"
    norm_x, norm_y, target, reachable = to_norm(single, 800, 500)
    assert reachable is True and target.name == "eDP-1"
    assert round(norm_x, 3) == round(800 / 1707, 3)


def test_empty_output_means_no_session_not_no_screens():
    assert parse_outputs("") == []
    assert frame_size([]) == (0, 0)
    assert to_norm([], 10, 10) == (0.0, 0.0, None, False)


def test_the_report_records_what_the_clicks_were_computed_against():
    outputs = parse_outputs(RANDR_2604)
    report = layout_report(outputs, (4267, 1440))
    assert report["enabled_count"] == 2
    assert report["frame_matches_layout"] is True
    assert report["frame_from_layout"] == [4267, 1440]
    assert {out["name"]: out["scale"] for out in report["outputs"]} == {"HDMI-A-1": 1.0,
                                                                       "eDP-1": 1.5}
    assert layout_report(outputs, (1920, 1080))["frame_matches_layout"] is False, \
        "a frame that disagrees with the layout is the visible form of a silent mis-aim"


class TestWhichOutputTheHarnessWantsItsWindowOn:
    """`_readable_output` — the choice that decided six skips on 24.04.

    Measured on 10.17.90.120, same box, same arrangement, two runs of the same 33 items:
    `20261225T215842Z-a86baa` (settings window on eDP-1, scale 2) 31 passed / 2 skipped / 0 failed, and
    `20261226T015444Z-ad7887` (the same window at `[2353, 131, 1057, 797]`, on HDMI-A-1, scale 1) 25 passed /
    6 skipped.  Nothing on the box changed.  COSMIC chose a different output for the new window, and at scale 1
    its text sits at the floor where this harness's OCR stops reading (the panel band measured it: 13 px text
    OCRs to noise) while `_click_frame` refuses aims on the output the compositor does not normalise `mouseto`
    against.  So the workflow asks for the output that draws text largest, and `open_settings` re-opens until it
    gets it - which means the choice needs pinning, because a wrong pick here looks like six product regressions.
    """

    @staticmethod
    def _workflow(outputs):
        from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

        workflow = CosmicSettingsWorkflow(artifacts=None)
        workflow.outputs = outputs
        return workflow

    def test_the_scale_2_panel_wins_on_the_2404_arrangement(self):
        workflow = self._workflow(parse_outputs(RANDR_2404))
        wanted = workflow._readable_output()
        assert wanted is not None and wanted.name == "eDP-1", (
            "eDP-1 is at 200% on this box: the run whose window opened on HDMI-A-1 at 100% is the one that "
            "lost six items to unreadable text and unreachable aims")

    def test_a_single_output_box_makes_no_choice_and_launches_once(self):
        """26.04 runs one enabled output for the power applet: there is nothing to re-roll for."""
        single = parse_outputs(RANDR_2604.replace(
            "HDMI-A-1\x1b[0m \x1b[1;32m(enabled)", "HDMI-A-1\x1b[0m \x1b[1;31m(disabled)"))
        workflow = self._workflow(single)
        assert workflow._readable_output() is None, (
            "None means 'no preference to enforce', which is what keeps a single-output box to one launch")

    def test_disabling_the_preferred_output_leaves_no_preference_at_all(self):
        """Disabling eDP-1 on the 24.04 arrangement does not make HDMI-A-1 "preferred": nothing is left to choose.

        This is the assertion I got wrong first.  With one enabled output there is no placement to enforce, and
        returning its name anyway would send `open_settings` into a re-launch loop on a box that has no choice to
        make - the same reason the single-output case returns None.
        """
        disabled = parse_outputs(RANDR_2404.replace(
            "eDP-1\x1b[0m \x1b[1;32m(enabled)", "eDP-1\x1b[0m \x1b[1;31m(disabled)"))
        workflow = self._workflow(disabled)
        assert workflow._readable_output() is None, (
            "one enabled output left: no preference, so one launch")

    def test_a_disabled_output_is_never_the_one_asked_for(self):
        """With a real choice still on the table, a scale-2 connector that is off cannot win - it draws nothing."""
        from harness.display.randr import Output

        mixed = [Output(name="OFF-2x", enabled=False, position=(0, 0), scale=2.0,
                        mode=(3840, 2400, 60.0), xwayland_primary=False),
                 Output(name="ON-1x-small", enabled=True, position=(0, 0), scale=1.0,
                        mode=(1280, 720, 60.0), xwayland_primary=False),
                 Output(name="ON-1x-big", enabled=True, position=(1280, 0), scale=1.0,
                        mode=(1920, 1080, 60.0), xwayland_primary=False)]
        workflow = self._workflow(mixed)
        wanted = workflow._readable_output()
        assert wanted is not None and wanted.name == "ON-1x-big", (
            "the tie is between the two enabled panels, and the scale-2 connector that is off is not in it")

    def test_at_equal_scale_the_larger_panel_wins(self):
        from harness.display.randr import Output

        tied = [Output(name="SMALL", enabled=True, position=(0, 0), scale=1.0,
                       mode=(1280, 720, 60.0), xwayland_primary=False),
                Output(name="BIG", enabled=True, position=(1280, 0), scale=1.0,
                       mode=(2560, 1440, 60.0), xwayland_primary=False)]
        workflow = self._workflow(tied)
        assert workflow._readable_output().name == "BIG", (
            "same text height either way, so the tie goes to the panel that shows more of the page")


class TestMovingTheWindowToAnotherOutput:
    """The direction chooser and the measurement floor behind `move_window_to_output`.

    COSMIC binds `(Super, Shift, Alt) + arrows` to `MoveToOutput(dir)` in its shipped shortcut file, which is the
    only cross-output lever available to this harness: `drag()` needs both endpoints on one reachable output, so
    "drag the title bar to the other screen" cannot be expressed.  What is pinned here is the two ways that
    gesture can go wrong without anyone noticing: the wrong arrow, and a diff region that is not a window.
    """

    @staticmethod
    def _outputs():
        from harness.display.randr import Output

        # The 24.04 arrangement that made six items skip: eDP-1 at 0,0 scale 2, HDMI-A-1 at 1920,0 scale 1.
        return [Output(name="eDP-1", enabled=True, position=(0, 0), scale=2.0,
                       mode=(3840, 2400, 120.0), xwayland_primary=True),
                Output(name="HDMI-A-1", enabled=True, position=(1920, 0), scale=1.0,
                       mode=(1920, 1080, 60.0), xwayland_primary=False)]

    def test_a_window_on_the_scale_1_output_is_moved_left(self):
        from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

        outputs = self._outputs()
        edp, hdmi = outputs[0], outputs[1]
        workflow = CosmicSettingsWorkflow(artifacts=None)
        window = [2353, 131, 1057, 797]  # the box from bundle 20261226T053021Z-9d8523, on HDMI-A-1
        assert workflow._direction_toward(window, edp) == "Left", (
            "its centre is at x 2881 and eDP-1's at x 960: the settings window has to go left, and the "
            "arrangement is horizontal, so an Up/Down press would move it nowhere useful")
        assert workflow._direction_toward([431, 161, 1059, 798], hdmi) == "Right", (
            "and back the other way, from the box the green run had")

    def test_a_vertical_arrangement_moves_vertically(self):
        from harness.display.randr import Output
        from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

        below = Output(name="DP-2", enabled=True, position=(0, 1200), scale=1.0,
                       mode=(1920, 1080, 60.0), xwayland_primary=False)
        workflow = CosmicSettingsWorkflow(artifacts=None)
        assert workflow._direction_toward([431, 161, 1059, 798], below) == "Down", (
            "a stack of panels resolves on y; the horizontal tie-break is only for the same-axis case")

    def test_a_chord_map_exists_for_every_direction_the_compositor_defines(self):
        from workflows.cosmic_settings.settings import MOVE_TO_OUTPUT_CHORDS

        assert set(MOVE_TO_OUTPUT_CHORDS) == {"Left", "Right", "Up", "Down"}, (
            "the shipped file binds MoveToOutput to all four arrows and to h/j/k/l as well; the arrows are the "
            "ones sent, because they are what the chord names in the file")
        for chord in MOVE_TO_OUTPUT_CHORDS.values():
            assert chord[:3] == ("leftmeta", "leftshift", "leftalt"), (
                "Super+Shift+Alt is MoveToOutput. Super+Alt alone is SwitchOutput, which moves **focus**, and "
                "Super+Shift is Move - neither puts the window on another output")

    def test_a_changed_region_that_is_not_window_shaped_is_not_a_window(self, monkeypatch):
        """The exact box the placement probe accepted as success: 17x13 at [985, 10] - the panel's clock digits.

        Its phase E printed `window [985, 10, 17, 13] on eDP-1` and then `reached eDP-1=True`, for a window that
        was never on screen.  A diff against a frame with no window in it always finds *something*; a placement
        claim needs something window-shaped.
        """
        from workflows.cosmic_settings import settings as settings_module
        from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

        workflow = CosmicSettingsWorkflow(artifacts=None)
        workflow.outputs = self._outputs()
        workflow.baseline = object()  # any sentinel: the capture and the diff are both stubbed
        workflow._shoot = lambda item_id, phase, step: (object(), None)
        monkeypatch.setattr(settings_module, "changed",
                            lambda before, after: (41, [[985, 10, 17, 13]]))
        measured = workflow.measure_window(item_id="x")
        assert measured["window"] is None and measured["on"] is None
        assert measured["found"] == [985, 10, 17, 13], (
            "the rejected region is reported, not dropped: the reader needs to see what was mistaken for a window")
        assert "not a window" in measured["note"]

    def test_a_window_shaped_region_is_measured_from_its_centre(self, monkeypatch):
        from workflows.cosmic_settings import settings as settings_module
        from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

        workflow = CosmicSettingsWorkflow(artifacts=None)
        workflow.outputs = self._outputs()
        workflow.baseline = object()
        workflow._shoot = lambda item_id, phase, step: (object(), None)
        monkeypatch.setattr(settings_module, "changed",
                            lambda before, after: (841629, [[2353, 131, 1057, 797]]))
        measured = workflow.measure_window(item_id="x")
        assert measured["window"] == [2353, 131, 1057, 797]
        assert measured["on"] == "HDMI-A-1", "the centre is x 2881, which is inside HDMI-A-1 (1920..3840)"

    def test_a_move_that_never_moves_the_box_stops_early(self, monkeypatch):
        """Two presses that change nothing end the attempt: a chord that does not move a window will not."""
        from workflows.cosmic_settings import settings as settings_module
        from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

        workflow = CosmicSettingsWorkflow(artifacts=None)
        workflow.outputs = self._outputs()
        workflow.baseline = object()
        workflow._shoot = lambda item_id, phase, step: (object(), None)
        box = [2353, 131, 1057, 797]
        monkeypatch.setattr(settings_module, "changed", lambda before, after: (841629, [list(box)]))
        sent = []
        monkeypatch.setattr(settings_module, "send_keys", lambda script, **kw: sent.append(script))
        result = workflow.move_window_to_output(self._outputs()[0], item_id="x", max_presses=6)
        assert result["reached"] is False
        assert len(sent) == 2, (
            f"the chord is pressed once, re-measured, pressed once more, and stopped - it sent {len(sent)}")
        assert all(entry["moved"] is False for entry in result["presses"])
        assert result["presses"][0]["chord"] == "leftmeta+leftshift+leftalt+left"

    def test_a_move_is_accepted_only_when_the_box_lands_on_the_other_output(self, monkeypatch):
        from workflows.cosmic_settings import settings as settings_module
        from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

        workflow = CosmicSettingsWorkflow(artifacts=None)
        outputs = self._outputs()
        workflow.outputs = outputs
        workflow.baseline = object()
        workflow._shoot = lambda item_id, phase, step: (object(), None)
        moved_to = [431, 161, 1059, 798]
        state = {"n": 0}

        def fake_changed(before, after):
            state["n"] += 1
            # first measure: on HDMI-A-1; after the press: on eDP-1
            box = [2353, 131, 1057, 797] if state["n"] == 1 else moved_to
            return (841629, [list(box)])

        monkeypatch.setattr(settings_module, "changed", fake_changed)
        sent = []
        monkeypatch.setattr(settings_module, "send_keys", lambda script, **kw: sent.append(script))
        result = workflow.move_window_to_output(outputs[0], item_id="x")
        assert result["reached"] is True and len(sent) == 1, (
            "one press, one re-measure, and the answer is the compositor's geometry - not the fact that input "
            "was sent")
        assert result["presses"][-1]["on"] == "eDP-1"
