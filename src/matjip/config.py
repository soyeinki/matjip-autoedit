"""환경 변수 기반 설정."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    model: str
    whisper_model: str


def load_settings() -> Settings:
    load_dotenv()
    # 윈도우에서 뜨는 Hugging Face 심볼릭 링크 경고 숨김 (동작에는 영향 없음)
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    return Settings(
        model=os.getenv("MATJIP_MODEL", "claude-opus-5-5"),
        whisper_model=os.getenv("MATJIP_WHISPER_MODEL", "medium"),
    )
