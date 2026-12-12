from pathlib import Path

from matjip.render import LEAD_IN, TAIL, Segment, _segment_cmd, ass_subtitles, plan


def _line(clip, start, end, text="문장", caption=""):
    return {"clip": clip, "start": start, "end": end, "text": text, "caption": caption}


def test_plan_uses_voice_length_and_shifts_back():
    lines = [_line("01", 1.0, 3.0), _line("02", 8.0, 9.0)]
    voice = [{"n": 1, "found": True, "duration": 2.0, "file": "lines/a_01.wav"},
             {"n": 2, "found": True, "duration": 3.0, "file": "lines/a_02.wav"}]
    segs = plan(lines, voice, {"01": 20.0, "02": 10.0})
    assert segs[0].start == 1.0 and segs[0].length == round(2.0 + LEAD_IN + TAIL, 3)
    # 02는 8초부터 3.5초가 필요 → 10초 클립이라 앞으로 당김
    assert segs[1].start == round(10.0 - 3.5, 3) and segs[1].freeze == 0


def test_plan_freezes_when_clip_too_short():
    segs = plan([_line("01", 0, 1)], [{"n": 1, "found": True, "duration": 4.0, "file": "x.wav"}], {"01": 2.0})
    assert segs[0].start == 0 and segs[0].length == 2.0 and segs[0].freeze == 2.5


def test_plan_missing_voice_keeps_script_length():
    segs = plan([_line("01", 0, 3)], [{"n": 1, "found": False}], {"01": 10.0})
    assert segs[0].voice is None and segs[0].length == 3.0


def test_subtitle_timing_and_escape():
    segs = [Segment(1, "01", 0, 2.0, 0, Path("a.wav"), 1.5, "안녕 {x}", "짬뽕!"),
            Segment(2, "01", 2, 3.0, 0.5, Path("b.wav"), 2.0, "둘째", "")]
    ass = ass_subtitles(segs, "longform", "Malgun Gothic")
    assert "0:00:00.15,0:00:01.65,Narr,,0,0,0,,안녕 (x)" in ass
    assert "Cap,,0,0,0,,짬뽕!" not in ass  # 위쪽 강조 자막은 기본으로 끔
    assert "0:00:02.15,0:00:04.15,Narr" in ass


def test_shorts_crop_and_freeze():
    seg = Segment(1, "01", 1.0, 2.0, 0.5, None, 0, "t", "")
    cmd = _segment_cmd(seg, Path("src.mov"), Path("o.mkv"), "shorts", True)
    vf = cmd[cmd.index("-vf") + 1]
    assert "overlay=(W-w)/2:(H-h)/2" in vf and "boxblur" in vf and "tpad=stop_mode=clone:stop_duration=0.600" in vf
    assert cmd.index("-display_rotation") < cmd.index("-i")
    assert cmd[cmd.index("-frames:v") + 1] == "75"


def test_output_format_prefers_4k60_from_source(tmp_path):
    from matjip.render import output_format
    src = tmp_path / "a.mp4"
    src.write_bytes(b"x")
    c4k = {"source": str(src), "hdr": False, "source_size": "3840x2160", "source_fps": 59.94}
    assert output_format("longform", [c4k]) == ((3840, 2160), "60000/1001", True)
    c1080 = {**c4k, "source_size": "1920x1080", "source_fps": 29.97}
    # 원칙: 4K·60fps 원본이 하나라도 있으면 낮추지 않는다
    assert output_format("longform", [c4k, c1080]) == ((3840, 2160), "60000/1001", True)
    assert output_format("longform", [c1080]) == ((1920, 1080), "30000/1001", True)
    assert output_format("shorts", [c4k]) == ((2160, 3840), "60000/1001", True)
    hdr = {**c4k, "hdr": True}
    assert output_format("longform", [hdr])[2] is True   # HDR도 원본에서 (톤매핑)
    missing = {**c4k, "source": str(tmp_path / "none.mp4")}
    assert output_format("longform", [missing])[2] is False


def test_longform_segment_scales_from_source():
    seg = Segment(1, "01", 1.0, 2.0, 0, None, 0, "t", "")
    cmd = _segment_cmd(seg, Path("src.mov"), Path("o.mkv"), "longform", False, size=(3840, 2160), fps="60000/1001")
    vf = cmd[cmd.index("-vf") + 1]
    assert "scale=3840:2160" in vf and "fps=60000/1001" in vf


def test_snap_to_frames():
    from matjip.render import snap
    segs = [Segment(1, "01", 0, 2.013, 0, None, 0, "t", ""), Segment(2, "01", 0, 1.0, 0.51, None, 0, "t", "")]
    snap(segs, "60000/1001")
    for s in segs:
        n = (s.length + s.freeze) * 60000 / 1001
        assert abs(n - round(n)) < 1e-6
