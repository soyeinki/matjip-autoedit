"""클립에서 분석용 대표 프레임을 뽑는다."""

from __future__ import annotations

import subprocess
from pathlib import Path

FRAME_WIDTH = 768


def sample_times(duration: float, step: float = 3.0, min_n: int = 3, max_n: int = 8) -> list[float]:
    """클립 길이에 맞춰 고르게 나눈 구간의 가운데 시점들."""
    if duration <= 0:
        return [0.0]
    n = max(min_n, min(max_n, round(duration / step)))
    seg = duration / n
    return [round(seg * (k + 0.5), 2) for k in range(n)]


def extract(clip: Path, times: list[float], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for t in times:
        out = out_dir / f"{clip.stem}_{t:06.2f}.jpg"
        if not out.exists():
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(clip),
                 "-frames:v", "1", "-vf", f"scale={FRAME_WIDTH}:-2", "-q:v", "4", str(out)],
                check=True,
            )
        paths.append(out)
    return paths
