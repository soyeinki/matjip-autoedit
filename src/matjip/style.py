"""운영자 말투 학습.

녹음을 정리할 때(`matjip voice`) 대본과 실제로 읽은 말을 비교해, 운영자가 바꿔 읽는 습관을
work/_말투/style.json 에 계속 쌓는다. `matjip script` 는 이 규칙과 예시를 보고 처음부터 그 말투로 쓴다.

- 자막은 대본 그대로 둔다 (운영자 지시). 말투는 다음 대본부터 반영한다.
- Whisper 받아쓰기 오류(동음이의, 숫자 표기, 띄어쓰기)는 말투가 아니므로 Claude가 걸러낸다.

matjip style            → 지금까지 배운 말투 보기
matjip style <영상>     → 그 영상 녹음으로 다시 학습
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .config import load_settings
from .llm import client
from .voice import norm
from .workspace import Shoot, work_root, write_json

MAX_EXAMPLES = 80

SCHEMA = {
    "type": "object",
    "properties": {
        "rules": {"type": "array", "items": {"type": "string"},
                  "description": "운영자 말투 규칙. 구체적으로, 대본 작성자가 바로 따를 수 있게 (예: '~해요' 대신 '~하더라고요'를 자주 씀)"},
        "examples": {"type": "array", "items": {
            "type": "object",
            "properties": {"script": {"type": "string"}, "spoken": {"type": "string"}},
            "required": ["script", "spoken"], "additionalProperties": False},
            "description": "이번 녹음에서 말투가 잘 드러난 대본→실제 읽은 문장 (받아쓰기 오류는 실제 말로 바로잡아서)"},
    },
    "required": ["rules", "examples"],
    "additionalProperties": False,
}

SYSTEM = (
    "당신은 유튜브 내레이션 대본 작가의 보조입니다. 운영자가 대본을 녹음하면서 바꿔 읽은 부분을 보고 "
    "운영자 고유의 말투 규칙을 정리합니다. 입력의 '실제로 읽은 말'은 음성 인식(Whisper) 결과라 "
    "동음이의어, 숫자 표기(열다섯/15), 띄어쓰기, 비슷한 발음 단어(아내는/안에는) 같은 인식 오류가 섞여 있습니다. "
    "이런 오류는 말투가 아니니 무시하세요. 어미, 감탄사, 강조 표현, 어순, 자주 쓰는 단어, 빼거나 덧붙이는 말처럼 "
    "운영자가 일부러 바꾼 것만 규칙으로 만드세요. 기존 규칙은 새 근거와 맞게 다듬어 유지하고, 근거가 약한 규칙은 빼세요. "
    "규칙은 15개 이내, 모든 텍스트는 한국어로."
)


def style_dir() -> Path:
    return work_root() / "_말투"


def load() -> dict:
    p = style_dir() / "style.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"rules": [], "examples": [], "learned_from": []}


def diffs(voice_json: dict) -> list[dict]:
    """대본과 실제 읽은 말이 달라진 문장만."""
    out = []
    for e in voice_json.get("lines", []):
        spoken = e.get("spoken", "")
        if e.get("found") and spoken and norm(spoken) != norm(e["text"]):
            out.append({"script": e["text"], "spoken": spoken.strip()})
    return out


def learn(name: str) -> dict | None:
    shoot = Shoot(name)
    pairs = []
    for part in ("longform", "shorts"):
        p = shoot.root / f"voice_{part}.json"
        if p.exists():
            pairs += diffs(json.loads(p.read_text(encoding="utf-8")))
    if not pairs:
        print("말투 학습: 대본과 다르게 읽은 문장이 없어 건너뜀")
        return None
    current = load()
    prompt = (
        "## 지금까지 정리된 말투 규칙\n" + ("\n".join(f"- {r}" for r in current["rules"]) or "(없음)") +
        "\n\n## 이번 녹음: 대본 → 실제로 읽은 말 (음성 인식 결과)\n" +
        "\n".join(f"- 대본: {p['script']}\n  읽음: {p['spoken']}" for p in pairs)
    )
    resp = client().beta.messages.create(
        model=load_settings().model, max_tokens=8000, system=SYSTEM,
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        messages=[{"role": "user", "content": prompt}],
    )
    if resp.stop_reason in {"refusal", "max_tokens"}:
        raise RuntimeError(f"말투 학습 실패: {resp.stop_reason}")
    got = json.loads("".join(b.text for b in resp.content if b.type == "text"))
    new_examples = [{**x, "from": shoot.name} for x in got["examples"]]
    keep = [x for x in current["examples"] if x.get("from") != shoot.name]
    data = {
        "rules": got["rules"],
        "examples": (keep + new_examples)[-MAX_EXAMPLES:],
        "learned_from": sorted(set(current.get("learned_from", [])) | {shoot.name}),
        "updated": date.today().isoformat(),
    }
    write_json(style_dir() / "style.json", data)
    (style_dir() / "말투.md").write_text(to_markdown(data), encoding="utf-8")
    write_json(shoot.root / "style_diffs.json", pairs)
    print(f"말투 학습: 다르게 읽은 문장 {len(pairs)}개 → 규칙 {len(data['rules'])}개 ({style_dir() / '말투.md'})")
    return data


def to_markdown(data: dict) -> str:
    out = ["# 운영자 말투", "", f"학습한 영상: {', '.join(data.get('learned_from', []))}", "", "## 규칙", ""]
    out += [f"- {r}" for r in data["rules"]]
    out += ["", "## 예시 (대본 → 실제로 읽은 말)", ""]
    out += [f"- {x['script']}\n  → {x['spoken']}" for x in data["examples"][-30:]]
    return "\n".join(out) + "\n"


def prompt_block(n_examples: int = 15) -> str:
    """대본 작성 프롬프트에 넣을 말투 안내."""
    data = load()
    if not data["rules"]:
        return ""
    ex = "\n".join(f"- 대본: {x['script']} → 실제: {x['spoken']}" for x in data["examples"][-n_examples:])
    return ("## 운영자 말투 (지난 녹음에서 학습, 처음부터 이 말투로 쓸 것)\n" +
            "\n".join(f"- {r}" for r in data["rules"]) + f"\n\n### 실제로 바꿔 읽은 예\n{ex}\n\n")


def show() -> None:
    data = load()
    print(to_markdown(data) if data["rules"] else "아직 학습한 말투가 없습니다.")
