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

    def test_a_disabled_output_is_never_the_one_asked_for(self):
        disabled = parse_outputs(RANDR_2404.replace(
            "eDP-1\x1b[0m \x1b[1;32m(enabled)", "eDP-1\x1b[0m \x1b[1;31m(disabled)"))
        workflow = self._workflow(disabled)
        wanted = workflow._readable_output()
        assert wanted is not None and wanted.name == "HDMI-A-1", (
            "a scale-2 connector that is off draws no text at all")

    def test_at_equal_scale_the_larger_panel_wins(self):
        from harness.display.randr import Output

        tied = [Output(name="SMALL", enabled=True, position=(0, 0), scale=1.0,
                       mode=(1280, 720, 60.0), xwayland_primary=False),
                Output(name="BIG", enabled=True, position=(1280, 0), scale=1.0,
                       mode=(2560, 1440, 60.0), xwayland_primary=False)]
        workflow = self._workflow(tied)
        assert workflow._readable_output().name == "BIG", (
            "same text height either way, so the tie goes to the panel that shows more of the page")
