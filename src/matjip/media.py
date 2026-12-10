"""ffprobe로 촬영 클립 정보를 읽는다."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

VIDEO_EXTS = {".mp4", ".mov", ".m4v"}


@dataclass
class ClipInfo:
    path: Path
    device: str
    width: int
    height: int
    fps: float
    duration: float
    codec: str
    hdr: bool
    created: str

    @property
    def orientation(self) -> str:
        return "가로" if self.width >= self.height else "세로"


def find_clips(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO_EXTS)


def _fps(rate: str) -> float:
    num, _, den = rate.partition("/")
    return round(float(num) / float(den or 1), 2) if float(den or 1) else 0.0


def _device(tags: dict) -> str:
    text = " ".join(str(v) for v in tags.values()).lower()
    if "iphone" in text or "apple" in text:
        return "아이폰"
    if "dji" in text or "osmo" in text or "pocket" in text:
        return "오즈모"
    return "알 수 없음"


def probe(path: Path) -> ClipInfo:
    if not shutil.which("ffprobe"):
        raise RuntimeError("ffprobe를 찾을 수 없습니다. ffmpeg를 설치하세요.")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True, encoding="utf-8",
    ).stdout
    data = json.loads(out)
    video = next(s for s in data["streams"] if s.get("codec_type") == "video")
    fmt = data.get("format", {})
    tags = {**fmt.get("tags", {}), **video.get("tags", {})}
    width, height = int(video["width"]), int(video["height"])
    # 세로로 회전 정보가 붙은 클립은 가로·세로를 바꿔서 본다
    rotation = abs(int(video.get("tags", {}).get("rotate", 0) or 0))
    for side in video.get("side_data_list", []):
        rotation = abs(int(side.get("rotation", rotation) or rotation))
    if rotation in (90, 270):
        width, height = height, width
    transfer = video.get("color_transfer", "")
    return ClipInfo(
        path=path,
        device=_device(tags),
        width=width,
        height=height,
        fps=_fps(video.get("avg_frame_rate", "0/1")),
        duration=round(float(fmt.get("duration", 0)), 1),
        codec=video.get("codec_name", ""),
        hdr=transfer in {"arib-std-b67", "smpte2084"},
        created=tags.get("creation_time", ""),
    )
