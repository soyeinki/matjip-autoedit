"""5단계: 썸네일 후보 만들기.

matjip thumbnail <이름>            → Claude가 베스트 장면 프레임을 보고 후보 3개(장면+문구)를 고른 뒤 그림을 만든다
matjip thumbnail <이름> --rerender → work/<이름>/out/thumbs/thumbs.json 을 손으로 고친 뒤 그림만 다시 만든다

결과: out/thumbs/thumb_1.jpg … (1280x720), 한눈에 보는 thumbs_all.jpg
글꼴: Black Han Sans (채널 프로필과 같은 글꼴, OFL 라이선스로 함께 배포)
"""

from __future__ import annotations

import json
import subprocess
from importlib import resources
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from . import frames as frames_mod
from .analyze import _image_block
from .config import load_settings
from .llm import client
from .workspace import Shoot, write_json

W, H = 1280, 720
RED, YELLOW, WHITE, BLACK = (255, 31, 75), (255, 205, 0), (255, 255, 255), (0, 0, 0)
POSITIONS = ["left", "right", "bottom"]

SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "frame": {"type": "integer", "description": "고른 프레임 번호"},
                    "lines": {"type": "array", "items": {"type": "string"},
                              "description": "썸네일 큰 글자 1~2줄, 한 줄에 9자 이내"},
                    "accent": {"type": "integer", "description": "노란색으로 강조할 줄 번호(0부터)"},
                    "position": {"type": "string", "enum": POSITIONS,
                                 "description": "글자를 놓을 곳. 음식이 가려지지 않는 빈 쪽"},
                    "badge": {"type": "string", "description": "왼쪽 위 빨간 딱지 (가게 지역·이름 등, 10자 이내)"},
                    "title_idea": {"type": "string", "description": "이 썸네일에 어울리는 영상 제목 예시"},
                    "why": {"type": "string"},
                },
                "required": ["frame", "lines", "accent", "position", "badge", "title_idea", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["candidates"],
    "additionalProperties": False,
}

SYSTEM = (
    "당신은 구독자 10만 이상 맛집 유튜브 채널의 썸네일 디자이너입니다. 번호가 붙은 프레임과 가게 메모를 보고 "
    "클릭하고 싶어지는 썸네일 후보를 서로 다른 방향으로 3개 고르세요. "
    "프레임은 음식이 크고 선명하고 먹음직스러운 것(김, 윤기, 면발, 단면)을 고르고 흔들리거나 어두운 것은 피하세요. "
    "문구는 짧고 굵게, 한 줄 9자 이내 1~2줄. 메모에 있는 사실만 쓰고 과장·허위는 쓰지 마세요. "
    "같은 프레임을 두 번 고르지 마세요. 모든 텍스트는 한국어로."
)


def font(size: int) -> ImageFont.FreeTypeFont:
    path = resources.files("matjip") / "assets" / "BlackHanSans-Regular.ttf"
    return ImageFont.truetype(str(path), size)


def candidate_times(scenes: dict, limit: int = 8) -> list[tuple[str, float]]:
    """베스트 장면마다 앞·가운데·뒤 3장 + 클립별 대표 프레임."""
    out: list[tuple[str, float]] = []
    for m in scenes.get("summary", {}).get("top_moments", [])[:limit]:
        s, e = float(m["start"]), float(m["end"])
        for t in (s + (e - s) * 0.2, (s + e) / 2, s + (e - s) * 0.8):
            out.append((m["clip"], round(t, 2)))
    for c in scenes["clips"]:
        out.append((c["id"], round(float(c.get("best_frame_time", 0)), 2)))
    seen, uniq = set(), []
    for k in out:
        if k not in seen:
            seen.add(k)
            uniq.append(k)
    return uniq


def grab(clip: Path, t: float, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(clip), "-frames:v", "1",
                    "-q:v", "2", str(out)], check=True)
    return out


def _fit(draw: ImageDraw.ImageDraw, lines: list[str], max_w: int, start: int) -> tuple[ImageFont.FreeTypeFont, int]:
    size = start
    while size > 40:
        f = font(size)
        if max(draw.textlength(l, font=f) for l in lines) <= max_w:
            return f, size
        size -= 6
    return font(size), size


def _text3d(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, f, fill, depth: int) -> None:
    x, y = xy
    stroke = max(4, depth // 2)
    for d in range(depth, 0, -1):  # 채널 프로필처럼 빨간 입체 그림자
        draw.text((x + d, y + d), text, font=f, fill=RED, stroke_width=stroke, stroke_fill=BLACK)
    draw.text((x, y), text, font=f, fill=fill, stroke_width=stroke, stroke_fill=BLACK)


def compose(frame: Path, spec: dict, out: Path) -> Path:
    img = Image.open(frame).convert("RGB")
    scale = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - W) // 2, (img.height - H) // 2
    img = img.crop((left, top, left + W, top + H))
    img = ImageEnhance.Color(img).enhance(1.18)
    img = ImageEnhance.Contrast(img).enhance(1.08)

    pos = spec.get("position", "left")
    shade = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shade)
    for i in range(W if pos != "bottom" else H):
        if pos == "left":
            a = max(0, 170 - int(i / (W * 0.55) * 170))
            sd.line([(i, 0), (i, H)], fill=a)
        elif pos == "right":
            a = max(0, 170 - int(i / (W * 0.55) * 170))
            sd.line([(W - 1 - i, 0), (W - 1 - i, H)], fill=a)
        else:
            a = max(0, 180 - int(i / (H * 0.5) * 180))
            sd.line([(0, H - 1 - i), (W, H - 1 - i)], fill=a)
    img = Image.composite(Image.new("RGB", (W, H), BLACK), img, shade)

    draw = ImageDraw.Draw(img)
    lines = [l for l in spec["lines"] if l.strip()][:2]
    max_w = int(W * (0.9 if pos == "bottom" else 0.56))
    f, size = _fit(draw, lines, max_w, 150)
    depth = max(6, size // 14)
    gap = int(size * 0.18)
    block_h = len(lines) * size + (len(lines) - 1) * gap
    y = (H - block_h) // 2 + 30 if pos != "bottom" else H - block_h - 50
    for i, line in enumerate(lines):
        tw = draw.textlength(line, font=f)
        x = {"left": 50, "right": W - 50 - tw - depth, "bottom": (W - tw) / 2}[pos]
        _text3d(draw, (int(x), y), line, f, YELLOW if i == spec.get("accent", 0) else WHITE, depth)
        y += size + gap

    badge = spec.get("badge", "").strip()
    if badge:
        bf = font(52)
        bw = int(draw.textlength(badge, font=bf))
        bx, by = 40, 34
        draw.rounded_rectangle((bx + 7, by + 7, bx + bw + 47, by + 85), 16, fill=BLACK)
        draw.rounded_rectangle((bx, by, bx + bw + 40, by + 78), 16, fill=RED, outline=BLACK, width=5)
        draw.text((bx + 20, by + 8), badge, font=bf, fill=WHITE)

    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=92)
    return out


def contact_sheet(paths: list[Path], out: Path) -> Path:
    tw, th = 640, 360
    cols = 2
    rows = (len(paths) + 1) // 2
    sheet = Image.new("RGB", (tw * cols + 30, (th + 50) * rows + 10), (30, 30, 30))
    d = ImageDraw.Draw(sheet)
    for i, p in enumerate(paths):
        x, y = 10 + (i % cols) * (tw + 10), 10 + (i // cols) * (th + 50)
        sheet.paste(Image.open(p).resize((tw, th)), (x, y + 40))
        d.text((x, y), f"후보 {i + 1}", font=font(32), fill=WHITE)
    sheet.save(out, quality=88)
    return out


def choose(shoot: Shoot, scenes: dict, picks: list[tuple[str, float]], files: list[Path]) -> list[dict]:
    memo_path = shoot.root / "memo.md"
    memo = memo_path.read_text(encoding="utf-8") if memo_path.exists() else ""
    summary = scenes.get("summary", {})
    content: list[dict] = [{"type": "text", "text": (
        f"가게: {summary.get('restaurant', '')}\n음식: {', '.join(f['name'] for f in summary.get('foods', []))}\n\n"
        f"## 운영자 메모\n{memo.strip()}\n\n아래는 후보 프레임입니다.")}]
    for i, ((clip, t), path) in enumerate(zip(picks, files)):
        content.append({"type": "text", "text": f"[프레임 {i}] 클립 {clip}, {t:.1f}초"})
        content.append(_image_block(path))
    resp = client().beta.messages.create(
        model=load_settings().model, max_tokens=8000, system=SYSTEM,
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        messages=[{"role": "user", "content": content}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude가 요청을 거절했습니다.")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("응답이 너무 길어 잘렸습니다.")
    data = json.loads("".join(b.text for b in resp.content if b.type == "text"))
    out = []
    for c in data["candidates"]:
        if 0 <= c["frame"] < len(picks):
            clip, t = picks[c["frame"]]
            out.append({**{k: v for k, v in c.items() if k != "frame"}, "clip": clip, "time": t})
    return out


def run(name: str, rerender: bool = False) -> Path:
    shoot = Shoot(name)
    thumbs = shoot.root / "out" / "thumbs"
    spec_path = thumbs / "thumbs.json"
    clips = {c["id"]: c for c in shoot.load_manifest()["clips"]}

    if rerender:
        if not spec_path.exists():
            raise FileNotFoundError(f"{spec_path} 이 없습니다. 먼저 --rerender 없이 실행하세요.")
        specs = json.loads(spec_path.read_text(encoding="utf-8"))
    else:
        scenes = json.loads(shoot.scenes_path.read_text(encoding="utf-8"))
        picks = [(c, t) for c, t in candidate_times(scenes) if c in clips]
        print(f"후보 프레임 {len(picks)}장 뽑는 중")
        files = [frames_mod.extract(shoot.clips_dir / clips[c]["file"], [t], thumbs / "frames")[0] for c, t in picks]
        print("Claude가 장면과 문구 고르는 중")
        specs = choose(shoot, scenes, picks, files)
        write_json(spec_path, specs)

    made = []
    for i, spec in enumerate(specs, start=1):
        frame = grab(shoot.clips_dir / clips[spec["clip"]]["file"], float(spec["time"]),
                     thumbs / "frames" / f"full_{i}.jpg")
        made.append(compose(frame, spec, thumbs / f"thumb_{i}.jpg"))
        print(f"후보 {i}: {' / '.join(spec['lines'])}  (클립 {spec['clip']} {spec['time']}초)  제목 예: {spec.get('title_idea', '')}")
    sheet = contact_sheet(made, thumbs / "thumbs_all.jpg")
    print(f"\n완료: {sheet}\n문구·장면을 바꾸려면 {spec_path.name} 을 고치고 --rerender")
    return sheet
