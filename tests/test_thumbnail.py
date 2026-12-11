from PIL import Image

from matjip.thumbnail import H, W, candidate_times, compose


def test_candidate_times_dedup_and_order():
    scenes = {"summary": {"top_moments": [{"clip": "02", "start": 10, "end": 15, "reason": ""}]},
              "clips": [{"id": "01", "best_frame_time": 3.0}, {"id": "02", "best_frame_time": 12.5}]}
    assert candidate_times(scenes) == [("02", 11.0), ("02", 12.5), ("02", 14.0), ("01", 3.0)]


def test_compose_size(tmp_path):
    src = tmp_path / "f.jpg"
    Image.new("RGB", (1920, 1080), (200, 80, 40)).save(src)
    for pos in ("left", "right", "bottom"):
        out = compose(src, {"lines": ["부부가 15번 간", "짬뽕 1등집"], "accent": 1, "position": pos,
                            "badge": "여주 유가장"}, tmp_path / f"t_{pos}.jpg")
        assert Image.open(out).size == (W, H)
