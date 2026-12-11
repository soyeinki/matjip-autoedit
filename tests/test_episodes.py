import subprocess

from matjip import episodes
from matjip.workspace import Shoot


def _video(path):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:d=1", "-c:v", "libx264",
                    "-metadata", "creation_time=2026-07-05T12:00:00Z", str(path)], check=True)


def test_new_moves_inbox_into_numbered_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("MATJIP_WORK_DIR", str(tmp_path / "work"))
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "20260101_0001_옛가게").mkdir()   # 이전 영상 폴더
    _video(inbox / "a.mp4")
    (inbox / "본문.m4a").write_bytes(b"x")
    (inbox / "쇼츠.m4a").write_bytes(b"x")
    name = episodes.new("유 가장", "여주", inbox)
    assert name == "20260705_0002_유가장"
    assert (inbox / name / "a.mp4").exists() and not (inbox / "a.mp4").exists()
    shoot = Shoot("2")
    assert shoot.name == name and shoot.source_dir == (inbox / name).resolve()
    assert episodes.find_audio(shoot, "shorts").name == "쇼츠.m4a"
    assert episodes.find_audio(shoot, "longform").name == "본문.m4a"
    assert episodes.list_() == [name]
