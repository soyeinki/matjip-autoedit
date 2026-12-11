"""촬영 한 건(가게 하나)의 작업 폴더 구조."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


def work_root() -> Path:
    return Path(os.getenv("MATJIP_WORK_DIR", "work"))


def resolve_name(name: str) -> str:
    """'1', '0001' 처럼 번호만 줘도 work 안의 'YYYYMMDD_0001_상호' 폴더를 찾는다."""
    if (work_root() / name).exists() or not name.isdigit() or len(name) > 4:
        return name
    pattern = f"[0-9]*_{int(name):04d}_*"
    found = sorted(p.name for p in work_root().glob(pattern) if p.is_dir()) if work_root().exists() else []
    return found[0] if found else name


@dataclass
class Shoot:
    name: str

    def __post_init__(self):
        self.name = resolve_name(self.name)

    @property
    def episode_path(self) -> Path:
        return self.root / "episode.json"

    def episode(self) -> dict:
        return json.loads(self.episode_path.read_text(encoding="utf-8")) if self.episode_path.exists() else {}

    @property
    def source_dir(self) -> Path | None:
        d = self.episode().get("source_dir")
        return Path(d) if d else None

    @property
    def root(self) -> Path:
        return work_root() / self.name

    @property
    def clips_dir(self) -> Path:
        return self.root / "clips"

    @property
    def frames_dir(self) -> Path:
        return self.root / "frames"

    @property
    def manifest_path(self) -> Path:
        return self.root / "manifest.json"

    @property
    def scenes_path(self) -> Path:
        return self.root / "scenes.json"

    @property
    def scenes_md_path(self) -> Path:
        return self.root / "scenes.md"

    def load_manifest(self) -> dict:
        if not self.manifest_path.exists():
            raise FileNotFoundError(f"{self.manifest_path} 가 없습니다. 먼저 `matjip ingest` 를 실행하세요.")
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
