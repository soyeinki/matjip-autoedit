"""ffprobe로 촬영 클립 정보를 읽는다."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

VIDEO_EXTS = {".mp4", ".mov", ".m4v"}
HDR_TRANSFERS = {"arib-std-b67", "smpte2084"}


@dataclass
class ClipInfo:
    path: Path
    device: str
    width: int  # 회전을 반영한 화면 기준 너비
    height: int
    fps: float
    duration: float
    codec: str
    hdr: bool
    created: str
    rotation: int = 0
    bit_depth: int = 8
    video_index: int = 0
    has_audio: bool = True
    ignore_rotation: bool = False  # 잘못 붙은 회전 표시를 무시하고 저장된 그대로 쓴다

    @property
    def orientation(self) -> str:
        return "가로" if self.width >= self.height else "세로"

    @property
    def vertical(self) -> bool:
        return self.height > self.width


def find_clips(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS)


def _fps(rate: str) -> float:
    num, _, den = rate.partition("/")
    den_f = float(den or 1)
    return round(float(num) / den_f, 2) if den_f else 0.0


def _device(tags: dict) -> str:
    text = " ".join(str(v) for v in tags.values()).lower()
    if "iphone" in text or "apple" in text:
        return "아이폰"
    if "dji" in text or "osmo" in text or "pocket" in text:
        return "오즈모"
    return "알 수 없음"


def _rotation(video: dict) -> int:
    rotation = int(float(video.get("tags", {}).get("rotate", 0) or 0))
    for side in video.get("side_data_list", []):
        if "rotation" in side:
            rotation = int(float(side["rotation"]))
    return abs(rotation) % 360


def _main_video(streams: list[dict]) -> dict:
    """썸네일(MJPEG 첨부 그림)을 빼고 가장 큰 영상 스트림을 고른다."""
    videos = [
        s for s in streams
        if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        and s.get("codec_name") not in {"mjpeg", "png"}
    ] or [s for s in streams if s.get("codec_type") == "video"]
    return max(videos, key=lambda s: int(s.get("width", 0)) * int(s.get("height", 0)))


def _bit_depth(video: dict) -> int:
    pix = video.get("pix_fmt", "")
    for depth in (12, 10):
        if f"{depth}le" in pix or f"{depth}be" in pix:
            return depth
    return int(video.get("bits_per_raw_sample", 8) or 8)


def parse_probe(path: Path, data: dict) -> ClipInfo:
    streams = data.get("streams", [])
    video = _main_video(streams)
    fmt = data.get("format", {})
    tags = {**fmt.get("tags", {}), **video.get("tags", {})}
    width, height = int(video["width"]), int(video["height"])
    rotation = _rotation(video)
    if rotation in (90, 270):
        width, height = height, width
    return ClipInfo(
        path=path,
        device=_device(tags),
        width=width,
        height=height,
        fps=_fps(video.get("avg_frame_rate", "0/1")),
        duration=round(float(fmt.get("duration", 0)), 2),
        codec=video.get("codec_name", ""),
        hdr=video.get("color_transfer", "") in HDR_TRANSFERS,
        created=tags.get("creation_time", ""),
        rotation=rotation,
        bit_depth=_bit_depth(video),
        video_index=int(video.get("index", 0)),
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
    )


def probe(path: Path) -> ClipInfo:
    if not shutil.which("ffprobe"):
        raise RuntimeError("ffprobe를 찾을 수 없습니다. ffmpeg를 설치하고 PowerShell을 새로 여세요.")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, check=True, encoding="utf-8",
    ).stdout
    return parse_probe(path, json.loads(out))
