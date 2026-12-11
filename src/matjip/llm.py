"""Claude API 호출을 한곳에 모아둔 모듈."""

from __future__ import annotations

import anthropic

from .config import load_settings


def client() -> anthropic.Anthropic:
    # .env 를 먼저 읽어야 ANTHROPIC_API_KEY 가 보인다 (`ant auth login` 프로필도 자동 사용)
    load_settings()
    return anthropic.Anthropic()


def ask(prompt: str, *, effort: str = "low", max_tokens: int = 2000) -> str:
    """짧은 텍스트 요청 하나를 보내고 답을 문자열로 돌려준다."""
    settings = load_settings()
    response = client().beta.messages.create(
        model=settings.model,
        max_tokens=max_tokens,
        output_config={"effort": effort},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": prompt}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude가 요청을 거절했습니다.")
    return "".join(b.text for b in response.content if b.type == "text")
