"""2단계-2: 클립마다 대표 프레임을 Claude에게 보여주고 장면 목록을 만든다."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from . import frames as frames_mod
from .config import load_settings
from .llm import client
from .workspace import Shoot, write_json

SCENE_TYPES = ["외관·간판", "메뉴판", "실내·분위기", "음식 클로즈업", "조리·서빙", "먹는 장면", "기타"]
QUALITIES = ["좋음", "흔들림", "흐림", "어두움", "가림"]

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "클립 전체를 한 문장으로"},
        "food_items": {"type": "array", "items": {"type": "string"}},
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "scene_type": {"type": "string", "enum": SCENE_TYPES},
                    "description": {"type": "string"},
                    "quality": {"type": "string", "enum": QUALITIES},
                    "usable": {"type": "boolean"},
                    "highlight": {"type": "integer", "description": "1(평범)~5(꼭 써야 할 장면)"},
                    "faces": {"type": "boolean", "description": "알아볼 수 있는 사람 얼굴이 보이면 true"},
                },
                "required": ["start", "end", "scene_type", "description", "quality", "usable", "highlight", "faces"],
                "additionalProperties": False,
            },
        },
        "best_frame_time": {"type": "number", "description": "썸네일로 가장 좋은 프레임의 시각(초)"},
    },
    "required": ["summary", "food_items", "segments", "best_frame_time"],
    "additionalProperties": False,
}

SYSTEM = (
    "당신은 맛집 유튜브 영상 편집자입니다. 음식 위주로 촬영한 원본 클립의 프레임을 보고 "
    "편집에 쓸 장면 목록을 만듭니다. 나중에 이 목록으로 내레이션 대본과 컷 배치를 하므로, "
    "장면 설명은 화면에 실제로 보이는 것만 구체적으로 적으세요(음식 이름, 재료, 색, 김, 소스 등). "
    "보이지 않는 맛이나 가격은 추측하지 마세요. "
    "구간(segments)은 클립 0초부터 끝까지 빈틈없이 이어지게 나누고, 장면이 바뀌는 지점에서 끊으세요. "
    "흔들리거나 초점이 나가 쓰기 어려운 구간은 usable=false로 표시하세요. 모든 텍스트는 한국어로 쓰세요."
)


def _image_block(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def build_content(clip_entry: dict, frame_paths: list[Path], times: list[float],
                  previous: list[dict] | None = None) -> list[dict]:
    context = ""
    if previous:
        recent = "\n".join(f"- 클립 {c['id']}: {c['summary']}" for c in previous[-4:])
        context = f"앞선 클립들(같은 식사, 촬영 순서):\n{recent}\n이 흐름을 참고해 이어지는 장면을 해석하세요.\n\n"
    content: list[dict] = [{
        "type": "text",
        "text": (
            f"{context}클립 {clip_entry['id']} / 길이 {clip_entry['duration']:.1f}초 / "
            f"원본 {clip_entry['orientation']} 촬영 ({clip_entry['device']}). "
            "세로 원본은 흐린 배경 위에 가운데 놓인 형태입니다. 아래는 시각순 프레임입니다."
        ),
    }]
    for path, t in zip(frame_paths, times):
        content.append({"type": "text", "text": f"[{t:.1f}초]"})
        content.append(_image_block(path))
    return content


def analyze_clip(clip_entry: dict, frame_paths: list[Path], times: list[float],
                 previous: list[dict] | None = None) -> dict:
    settings = load_settings()
    response = client().beta.messages.create(
        model=settings.model,
        max_tokens=8000,
        system=SYSTEM,
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": build_content(clip_entry, frame_paths, times, previous)}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError(f"클립 {clip_entry['id']}: Claude가 분석을 거절했습니다.")
    if response.stop_reason == "max_tokens":
        raise RuntimeError(f"클립 {clip_entry['id']}: 응답이 너무 길어 잘렸습니다.")
    text = next(b.text for b in response.content if b.type == "text")
    return clean(json.loads(text), clip_entry["duration"])


def clean(result: dict, duration: float) -> dict:
    """구간 시각을 클립 길이 안으로 정리하고 시각순으로 정렬한다."""
    segs = []
    for s in sorted(result["segments"], key=lambda s: s["start"]):
        start = max(0.0, min(float(s["start"]), duration))
        end = max(start, min(float(s["end"]), duration))
        if end - start < 0.2:
            continue
        segs.append({**s, "start": round(start, 2), "end": round(end, 2),
                     "highlight": max(1, min(5, int(s["highlight"]))),
                     "faces": bool(s.get("faces", False))})
    result["segments"] = segs
    result["best_frame_time"] = round(max(0.0, min(float(result["best_frame_time"]), duration)), 2)
    return result


OVERVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "restaurant": {"type": "string", "description": "간판 등으로 확인된 가게 이름, 모르면 빈 문자열"},
        "foods": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "clips": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "clips"],
                "additionalProperties": False,
            },
        },
        "top_moments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "clip": {"type": "string"},
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "reason": {"type": "string"},
                },
                "required": ["clip", "start", "end", "reason"],
                "additionalProperties": False,
            },
        },
        "duplicates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "clips": {"type": "array", "items": {"type": "string"}},
                    "keep": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["clips", "keep", "note"],
                "additionalProperties": False,
            },
        },
        "flow": {"type": "string", "description": "촬영 흐름을 2~3문장으로"},
    },
    "required": ["restaurant", "foods", "top_moments", "duplicates", "flow"],
    "additionalProperties": False,
}

OVERVIEW_SYSTEM = (
    "당신은 맛집 유튜브 편집자입니다. 클립별 장면 분석 결과 전체를 보고 정리합니다. "
    "foods: 실제 메뉴(음식)만 남기고 같은 음식은 하나의 이름으로 합치세요(예: 공기밥·공깃밥·흰쌀밥 → 공깃밥). "
    "그릇, 종지, 수저 같은 식기와 '~로 보임' 같은 불확실한 표현은 빼고, 앞뒤 맥락으로 확인되는 음식으로 바로잡으세요. "
    "top_moments: 전체 영상 기준으로 가장 좋은 장면 6~8개를 좋은 순서대로 고르세요. 흔들리거나 쓸 수 없는 구간은 고르지 마세요. "
    "duplicates: 같은 대상을 거의 같은 구도로 두 번 이상 찍은 클립이 있으면 묶고 어느 쪽을 쓸지 고르세요. "
    "모든 텍스트는 한국어로 쓰세요."
)


def overview(clips: list[dict]) -> dict:
    settings = load_settings()
    compact = [
        {"id": c["id"], "duration": c["duration"], "orientation": c["orientation"], "summary": c["summary"],
         "food_items": c.get("food_items", []),
         "segments": [{k: s[k] for k in ("start", "end", "scene_type", "description", "quality", "usable", "highlight")}
                      for s in c["segments"]]}
        for c in clips
    ]
    response = client().beta.messages.create(
        model=settings.model,
        max_tokens=8000,
        system=OVERVIEW_SYSTEM,
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": OVERVIEW_SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": json.dumps(compact, ensure_ascii=False)}],
    )
    if response.stop_reason in {"refusal", "max_tokens"}:
        raise RuntimeError(f"전체 정리 실패: {response.stop_reason}")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)


def to_markdown(name: str, clips: list[dict], summary: dict | None = None) -> str:
    lines = [f"# {name} 장면 목록", ""]
    if summary:
        if summary.get("restaurant"):
            lines.append(f"가게: {summary['restaurant']}")
        lines.append(summary.get("flow", ""))
        lines.append("")
    usable = sum(s["end"] - s["start"] for c in clips for s in c["segments"] if s["usable"])
    total = sum(c["duration"] for c in clips)
    lines.append(f"클립 {len(clips)}개, 전체 {total:.0f}초 중 쓸 수 있는 구간 {usable:.0f}초")
    lines.append("")
    lines.append("| 클립 | 구간(초) | 장면 | 설명 | 상태 | 하이라이트 | 얼굴 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for c in clips:
        for s in c["segments"]:
            state = s["quality"] if s["usable"] else f"{s['quality']}(제외)"
            lines.append(
                f"| {c['id']} | {s['start']:.1f}~{s['end']:.1f} | {s['scene_type']} | "
                f"{s['description']} | {state} | {'★' * s['highlight']} | {'있음' if s.get('faces') else ''} |"
            )
    lines.append("")
    if summary:
        if summary.get("foods"):
            lines.append("## 등장 음식")
            lines.append("")
            for f in summary["foods"]:
                lines.append(f"- {f['name']} (클립 {', '.join(f['clips'])})")
            lines.append("")
        if summary.get("top_moments"):
            lines.append("## 베스트 장면 (전체 기준 순위)")
            lines.append("")
            for k, m in enumerate(summary["top_moments"], start=1):
                lines.append(f"{k}. 클립 {m['clip']} {m['start']:.1f}~{m['end']:.1f}초: {m['reason']}")
            lines.append("")
        if summary.get("duplicates"):
            lines.append("## 겹치는 클립")
            lines.append("")
            for d in summary["duplicates"]:
                lines.append(f"- 클립 {', '.join(d['clips'])} → {d['keep']} 사용 권장: {d['note']}")
            lines.append("")
    faces = sorted({c["id"] for c in clips for s in c["segments"] if s.get("faces")})
    if faces:
        lines.append(f"얼굴이 보이는 클립: {', '.join(faces)} (업로드 전 모자이크 또는 동의 확인 필요)")
    return "\n".join(lines) + "\n"


def run(name: str, force: bool = False) -> Path:
    shoot = Shoot(name)
    manifest = shoot.load_manifest()
    previous = {}
    if shoot.scenes_path.exists() and not force:
        previous = {c["id"]: c for c in json.loads(shoot.scenes_path.read_text(encoding="utf-8"))["clips"]}

    results = []
    clips = manifest["clips"]
    for entry in clips:
        if entry["id"] in previous:
            print(f"[{entry['id']}/{len(clips):02d}] 이미 분석됨, 건너뜀")
            results.append(previous[entry["id"]])
            continue
        print(f"[{entry['id']}/{len(clips):02d}] {entry['file']} 분석 중")
        clip_path = shoot.clips_dir / entry["file"]
        times = frames_mod.sample_times(entry["duration"])
        frame_paths = frames_mod.extract(clip_path, times, shoot.frames_dir)
        analysis = analyze_clip(entry, frame_paths, times, results)
        results.append({"id": entry["id"], "file": entry["file"], "duration": entry["duration"],
                        "orientation": entry["orientation"], **analysis})
        # 중간에 끊겨도 다시 실행하면 이어서 하도록 매번 저장
        write_json(shoot.scenes_path, {"name": name, "clips": results})

    print("전체 정리 중 (음식 목록, 베스트 장면, 겹치는 클립)")
    summary = overview(results)
    write_json(shoot.scenes_path, {"name": name, "summary": summary, "clips": results})
    shoot.scenes_md_path.write_text(to_markdown(name, results, summary), encoding="utf-8")
    print(f"\n완료: {shoot.scenes_md_path}")
    return shoot.scenes_md_path
