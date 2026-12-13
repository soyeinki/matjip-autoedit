"""3단계-1: 장면 목록과 맛 메모로 내레이션 대본을 만든다.

입력: work/<이름>/scenes.json, work/<이름>/memo.md (사용자가 쓴 맛 메모)
출력: work/<이름>/script.json, script.md (녹음용 대본)
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import load_settings
from .llm import client
from .workspace import Shoot, write_json

# 한국어 내레이션 평균 속도(음절/초). 실제 녹음 속도는 4단계에서 측정해 맞춘다.
SYLLABLES_PER_SEC = 6.0

LINE = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "읽을 내레이션 한두 문장"},
        "clip": {"type": "string", "description": "이 문장 동안 보여줄 클립 id"},
        "start": {"type": "number"},
        "end": {"type": "number"},
        "caption": {"type": "string", "description": "화면에 크게 띄울 강조 자막(없으면 빈 문자열)"},
    },
    "required": ["text", "clip", "start", "end", "caption"],
    "additionalProperties": False,
}

SCHEMA = {
    "type": "object",
    "properties": {
        "longform": {"type": "array", "items": LINE},
        "shorts": {"type": "array", "items": LINE},
        "missing": {"type": "array", "items": {"type": "string"},
                    "description": "대본에 넣고 싶었지만 메모에 없어 확인이 필요한 정보"},
    },
    "required": ["longform", "shorts", "missing"],
    "additionalProperties": False,
}

SYSTEM = f"""당신은 구독자 10만 이상 맛집 유튜브 채널의 대본 작가입니다. 음식 위주로 찍은 영상 위에 채널 운영자가 직접 녹음할 내레이션 대본을 씁니다.

원칙
- 운영자 본인의 말투로, 친구에게 추천하듯 자연스러운 구어체 존댓말(~요)로 씁니다. 과장된 광고 문구, 뻔한 감탄사 반복은 피합니다.
- 맛, 가격, 위치, 방문 경험은 반드시 맛 메모에 있는 내용만 씁니다. 메모에 없는 사실은 지어내지 말고 missing에 적습니다.
- 화면에 보이는 것은 장면 목록의 설명을 근거로 묘사합니다.
- 각 문장은 보여줄 클립 구간(clip, start, end)과 짝을 짓습니다. 쓸 수 있는(usable) 구간만 쓰고, 겹치는 클립은 권장된 쪽을 씁니다.
- 한 문장을 읽는 시간(글자 수 ÷ {SYLLABLES_PER_SEC}초)이 짝지은 구간 길이와 비슷하게 맞춥니다. 구간이 짧으면 문장을 짧게, 길면 두 문장으로 나눕니다.
- longform: 오프닝(가게 소개) → 상차림·메뉴 → 메인 음식 → 곁들임 → 마무리(총평, 재방문) 흐름. 전체 길이는 쓸 수 있는 영상 길이를 넘지 않게 합니다.
- shorts: 30~50초. 첫 문장에서 바로 시선을 끄는 한마디로 시작하고, 베스트 장면 위주로 고릅니다.
- caption은 가격, 단계 이름, 핵심 한마디처럼 화면에 크게 띄울 짧은 문구입니다. 필요 없으면 빈 문자열."""


def _footage_brief(scenes: dict) -> str:
    rows = []
    for c in scenes["clips"]:
        for s in c["segments"]:
            if s["usable"]:
                rows.append(f"{c['id']} {s['start']:.1f}~{s['end']:.1f}초 [{s['scene_type']}] ★{s['highlight']} {s['description']}")
    return "\n".join(rows)


def build_prompt(scenes: dict, memo: str) -> str:
    summary = scenes.get("summary", {})
    tops = "\n".join(f"- {m['clip']} {m['start']:.1f}~{m['end']:.1f}초: {m['reason']}"
                     for m in summary.get("top_moments", []))
    dups = "\n".join(f"- {', '.join(d['clips'])} → {d['keep']}: {d['note']}" for d in summary.get("duplicates", []))
    from .style import prompt_block
    return (
        prompt_block() +
        f"## 맛 메모 (운영자 작성)\n{memo.strip()}\n\n"
        f"## 촬영 흐름\n{summary.get('flow', '')}\n\n"
        f"## 쓸 수 있는 장면 (클립 id, 구간, 종류, 하이라이트, 설명)\n{_footage_brief(scenes)}\n\n"
        f"## 베스트 장면\n{tops}\n\n## 겹치는 클립\n{dups}\n"
    )


def estimate_seconds(text: str) -> float:
    syllables = sum(1 for ch in text if "가" <= ch <= "힣" or ch.isalnum())
    return round(syllables / SYLLABLES_PER_SEC, 1)


def to_markdown(name: str, result: dict) -> str:
    out = [f"# {name} 내레이션 대본", "",
           "번호 순서대로 읽어 주세요. 문장 사이에 1초쯤 쉬고, 틀리면 그 문장만 처음부터 다시 읽으면 됩니다.", ""]
    for title, key in (("본편", "longform"), ("쇼츠", "shorts")):
        lines = result[key]
        total = sum(estimate_seconds(l["text"]) for l in lines)
        out += [f"## {title} (약 {total:.0f}초)", ""]
        for n, l in enumerate(lines, start=1):
            out.append(f"{n}. {l['text']}")
            meta = f"    - 화면: 클립 {l['clip']} {l['start']:.1f}~{l['end']:.1f}초"
            if l["caption"]:
                meta += f" / 자막: {l['caption']}"
            out.append(meta)
        out.append("")
    if result["missing"]:
        out += ["## 확인이 필요한 정보", ""] + [f"- {m}" for m in result["missing"]] + [""]
    return "\n".join(out)


def run(name: str, memo_path: Path | None = None) -> Path:
    shoot = Shoot(name)
    if not shoot.scenes_path.exists():
        raise FileNotFoundError("scenes.json 이 없습니다. 먼저 `matjip analyze` 를 실행하세요.")
    memo_path = memo_path or shoot.root / "memo.md"
    if not memo_path.exists():
        raise FileNotFoundError(f"{memo_path} 에 맛 메모를 써 주세요.")
    scenes = json.loads(shoot.scenes_path.read_text(encoding="utf-8"))
    memo = memo_path.read_text(encoding="utf-8")

    print("대본 작성 중")
    # 긴 응답도 잘리지 않도록 스트리밍으로 받는다
    with client().beta.messages.stream(
        model=load_settings().model,
        max_tokens=64000,
        system=SYSTEM,
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": build_prompt(scenes, memo)}],
    ) as stream:
        response = stream.get_final_message()
    if response.stop_reason in {"refusal", "max_tokens"}:
        raise RuntimeError(f"대본 작성 실패: {response.stop_reason}")
    result = json.loads(next(b.text for b in response.content if b.type == "text"))
    for key in ("longform", "shorts"):
        for l in result[key]:
            l["est_seconds"] = estimate_seconds(l["text"])
    write_json(shoot.root / "script.json", result)
    md = shoot.root / "script.md"
    md.write_text(to_markdown(name, result), encoding="utf-8")
    print(f"완료: {md}")
    return md
