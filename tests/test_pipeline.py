from pathlib import Path

from matjip.analyze import clean, to_markdown
from matjip.frames import sample_times
from matjip.ingest import ffmpeg_command, order_clips, video_filter
from matjip.media import ClipInfo, parse_probe


def _clip(**kw):
    base = dict(path=Path("a.mp4"), device="오즈모", width=3840, height=2160, fps=59.94,
                duration=10.0, codec="hevc", hdr=False, created="2026-07-05T02:00:00Z")
    base.update(kw)
    return ClipInfo(**base)


def test_parse_probe_skips_thumbnail_and_reads_rotation():
    data = {
        "format": {"duration": "12.5", "tags": {"creation_time": "2026-07-05T02:00:00Z"}},
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "hevc", "width": 3072, "height": 1728,
             "pix_fmt": "yuv420p10le", "avg_frame_rate": "60000/1001", "color_transfer": "bt709",
             "tags": {"encoder": "DJI OsmoPocket4"},
             "side_data_list": [{"side_data_type": "Display Matrix", "rotation": -90}]},
            {"index": 1, "codec_type": "audio"},
            {"index": 4, "codec_type": "video", "codec_name": "mjpeg", "width": 960, "height": 540,
             "disposition": {"attached_pic": 1}},
        ],
    }
    c = parse_probe(Path("x.mp4"), data)
    assert c.video_index == 0
    assert (c.width, c.height) == (1728, 3072) and c.vertical
    assert c.rotation == 90 and c.bit_depth == 10 and c.device == "오즈모" and c.has_audio


def test_filters():
    assert "pad=1920:1080" in video_filter(_clip())
    assert "boxblur" in video_filter(_clip(width=1728, height=3072))
    assert "tonemap" in video_filter(_clip(hdr=True))
    assert "tonemap" not in video_filter(_clip())


def test_command_adds_silence_when_no_audio():
    cmd = ffmpeg_command(_clip(has_audio=False), Path("o.mp4"))
    assert "anullsrc=r=48000:cl=stereo" in cmd and "-shortest" in cmd


def test_order_by_creation_time():
    a = _clip(path=Path("b.mp4"), created="2026-07-05T03:00:00Z")
    b = _clip(path=Path("a.mp4"), created="2026-07-05T02:00:00Z")
    assert [c.path.name for c in order_clips([a, b])] == ["a.mp4", "b.mp4"]


def test_sample_times():
    assert sample_times(5.4) == [0.9, 2.7, 4.5]
    assert len(sample_times(28.7)) == 8
    assert all(0 < t < 28.7 for t in sample_times(28.7))


def test_clean_clamps_and_sorts():
    result = {"summary": "", "food_items": [], "best_frame_time": 99,
              "segments": [
                  {"start": 5, "end": 50, "scene_type": "먹는 장면", "description": "", "quality": "좋음", "usable": True, "highlight": 9},
                  {"start": 0, "end": 5, "scene_type": "음식 클로즈업", "description": "", "quality": "좋음", "usable": True, "highlight": 3},
              ]}
    out = clean(result, 10.0)
    assert [s["start"] for s in out["segments"]] == [0, 5]
    assert out["segments"][1]["end"] == 10.0 and out["segments"][1]["highlight"] == 5
    assert out["best_frame_time"] == 10.0
    md = to_markdown("t", [{"id": "01", "duration": 10.0, **out}])
    assert "| 01 | 0.0~5.0 | 음식 클로즈업" in md


def test_hwaccel_flag_and_candidates(monkeypatch):
    from matjip.ingest import hwaccel_candidates
    cmd = ffmpeg_command(_clip(bit_depth=10), Path("o.mp4"), "qsv", "h264_qsv")
    assert cmd[cmd.index("-hwaccel") + 1] == "qsv" and cmd.index("-hwaccel") < cmd.index("-i")
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph.startswith("[0:0]hwdownload,format=p010le") and graph.endswith("format=nv12[v]")
    assert "h264_qsv" in cmd
    plain = ffmpeg_command(_clip(), Path("o.mp4"))
    assert "-hwaccel" not in plain and "hwdownload" not in plain[plain.index("-filter_complex") + 1]
    monkeypatch.setenv("MATJIP_HWACCEL", "auto")
    assert hwaccel_candidates() == [("qsv", "h264_qsv"), ("qsv", "libx264"), (None, "libx264")]
    monkeypatch.setenv("MATJIP_HWACCEL", "none")
    assert hwaccel_candidates() == [(None, "libx264")]


def test_markdown_with_overview():
    clip = {"id": "05", "duration": 10.0, "summary": "", "food_items": [], "best_frame_time": 1.0,
            "segments": [{"start": 0, "end": 10, "scene_type": "먹는 장면", "description": "면 들기",
                          "quality": "좋음", "usable": True, "highlight": 5, "faces": True}]}
    summary = {"restaurant": "유가장", "flow": "흐름", "foods": [{"name": "짬뽕", "clips": ["05"]}],
               "top_moments": [{"clip": "05", "start": 0, "end": 3, "reason": "면 들기"}],
               "duplicates": [{"clips": ["03", "04"], "keep": "04", "note": "같은 상차림"}]}
    md = to_markdown("t", [clip], summary)
    assert "가게: 유가장" in md and "- 짬뽕 (클립 05)" in md
    assert "1. 클립 05 0.0~3.0초" in md and "03, 04 → 04" in md
    assert "얼굴이 보이는 클립: 05" in md


def test_video_options_do_not_leak_into_audio():
    for enc in ("libx264", "h264_qsv"):
        cmd = ffmpeg_command(_clip(), Path("o.mp4"), "qsv" if enc == "h264_qsv" else None, enc)
        assert cmd[cmd.index("-b:a") + 1] == "192k"
        for opt in ("-preset", "-crf", "-global_quality", "-look_ahead"):
            assert opt not in cmd, f"{opt} 에 :v 가 빠짐"


def test_ingest_skips_vertical_and_clears_stale(tmp_path, monkeypatch):
    import matjip.ingest as ing
    from matjip.workspace import Shoot
    monkeypatch.setenv("MATJIP_WORK_DIR", str(tmp_path / "work"))
    src = tmp_path / "raw"
    src.mkdir()
    for n in ("a.mp4", "b.mp4"):
        (src / n).write_bytes(b"")
    infos = {"a.mp4": _clip(path=src / "a.mp4", width=1728, height=3072, created="1"),
             "b.mp4": _clip(path=src / "b.mp4", created="2")}
    monkeypatch.setattr(ing, "probe", lambda p: infos[p.name])
    monkeypatch.setattr(ing, "convert", lambda clip, out: out.write_bytes(b"x") or "cpu")
    shoot = Shoot("t")
    shoot.clips_dir.mkdir(parents=True)
    (shoot.clips_dir / "01_a.mp4").write_bytes(b"old")
    shoot.scenes_path.write_text("{}", encoding="utf-8")
    ing.run(src, "t")
    assert sorted(f.name for f in shoot.clips_dir.iterdir()) == ["01_b.mp4"]
    assert not shoot.scenes_path.exists()
    assert [c["file"] for c in shoot.load_manifest()["clips"]] == ["01_b.mp4"]


def test_noautorotate_when_flag_ignored():
    cmd = ffmpeg_command(_clip(rotation=180, ignore_rotation=True), Path("o.mp4"), "qsv", "h264_qsv")
    k = cmd.index("-display_rotation")
    assert cmd[k + 1] == "0" and k < cmd.index("-i") and "-noautorotate" not in cmd
    assert "-display_rotation" not in ffmpeg_command(_clip(rotation=180), Path("o.mp4"))


def test_rotation_override_file(tmp_path, monkeypatch):
    from matjip.ingest import decide_rotation
    c = _clip(rotation=180)
    assert "무시" in decide_rotation(c, {"a": "ignore"}) and c.ignore_rotation
    c2 = _clip(rotation=0)
    assert decide_rotation(c2, {}) == "" and not c2.ignore_rotation
    monkeypatch.setenv("MATJIP_ROTATION_CHECK", "off")
    c3 = _clip(rotation=180)
    assert "꺼짐" in decide_rotation(c3, {}) and not c3.ignore_rotation
