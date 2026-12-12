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
# 짬뽕 톤: 고추기름 빨강, 주황, 크림, 짙은 갈색 테두리
CHILI, CHILI_DARK, ORANGE, CREAM, INK = (204, 38, 22), (120, 16, 8), (255, 176, 40), (255, 244, 220), (34, 10, 5)
POSITIONS = ["left", "right", "bottom", "center"]
BADGE_STYLES = ["title", "stack", "ribbon", "seal"]
TITLE_TOP, TITLE_BOT, TITLE_RED = (255, 170, 60), (214, 40, 20), (214, 40, 20)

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
                                 "description": "기본 디자인(가게 이름 위, 문구 아래 가운데)에서는 쓰지 않음. 다른 디자인용"},
                    "badge": {"type": "string", "description": "위쪽에 크게 넣을 '지역 가게이름' (예: 여주 유가장)"},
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
    "문구는 화면 아래 가운데에 들어가니 음식 중심이 화면 가운데~위쪽인 프레임을 고르세요. 문구는 짧고 굵게, 한 줄 9자 이내 1~2줄. 메모에 있는 사실만 쓰고 과장·허위는 쓰지 마세요. "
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


def grab(clip: Path, t: float, out: Path, ignore_rotation: bool = False, hdr: bool = False) -> Path:
    from .ingest import TONEMAP
    out.parent.mkdir(parents=True, exist_ok=True)
    rot = ["-display_rotation", "0"] if ignore_rotation else []
    vf = (TONEMAP + "," if hdr else "") + "format=yuvj420p"
    subprocess.run(["ffmpeg", "-y", "-v", "error", *rot, "-ss", f"{t:.2f}", "-i", str(clip), "-frames:v", "1",
                    "-vf", vf, "-q:v", "2", str(out)], check=True)
    return out


def grab_best(shoot: Shoot, clip: dict, t: float, out: Path) -> Path:
    """썸네일용 프레임은 화질을 위해 원본(4K)에서 뽑는다. 원본이 없을 때만 분석용 사본에서."""
    from .render import _source_ok, _source_path
    if _source_ok(clip, shoot):
        return grab(_source_path(clip, shoot), t, out, clip.get("ignore_rotation", False), bool(clip.get("hdr")))
    return grab(shoot.clips_dir / clip["file"], t, out)


def _fit(draw: ImageDraw.ImageDraw, lines: list[str], max_w: int, start: int) -> tuple[ImageFont.FreeTypeFont, int]:
    size = start
    while size > 40:
        f = font(size)
        if max(draw.textlength(l, font=f) for l in lines) <= max_w:
            return f, size
        size -= 6
    return font(size), size


def _outlined(draw: ImageDraw.ImageDraw, xy, text: str, f, fill, stroke: int, stroke_fill) -> None:
    # 테두리와 글자를 따로 그린다 (한 번에 그리면 '하'처럼 겹친 획의 속이 비어 아래 색이 비친다)
    draw.text(xy, text, font=f, fill=stroke_fill, stroke_width=stroke, stroke_fill=stroke_fill)
    draw.text(xy, text, font=f, fill=fill)


def _text3d(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, f, fill, depth: int,
            shadow=CHILI, ink=INK) -> None:
    x, y = xy
    stroke = max(4, depth // 2)
    for d in range(depth, 0, -1):  # 입체 그림자
        _outlined(draw, (x + d, y + d), text, f, shadow, stroke, ink)
    _outlined(draw, (x, y), text, f, fill, stroke, ink)


def _split_place(badge: str) -> tuple[str, str]:
    """'여주 유가장' → ('여주', '유가장'). 한 단어면 ('', 이름)."""
    parts = badge.split()
    return (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else ("", badge)


def draw_badge(img: Image.Image, badge: str, style: str) -> None:
    draw = ImageDraw.Draw(img)
    area, name = _split_place(badge)
    if style == "stack":
        # 작은 지역명 위에 큰 가게 이름, 크림 글자 + 고추기름 입체
        x, y = 44, 30
        if area:
            af = font(58)
            _outlined(draw, (x + 6, y), area, af, ORANGE, 6, INK)
            y += 66
        _text3d(draw, (x, y), name, font(150), CREAM, 12)
    elif style == "ribbon":
        # 왼쪽 위에서 시작하는 짙은 빨강 띠, 큰 크림 글자
        f = font(104)
        tw = int(draw.textlength(badge, font=f))
        band = Image.new("RGB", (tw + 150, 150))
        bd = ImageDraw.Draw(band)
        for i in range(band.width):
            t = i / band.width
            c = tuple(int(CHILI_DARK[k] + (CHILI[k] - CHILI_DARK[k]) * t) for k in range(3))
            bd.line([(i, 0), (i, band.height)], fill=c)
        mask = Image.new("L", band.size, 0)
        ImageDraw.Draw(mask).polygon([(0, 0), (band.width, 0), (band.width - 50, band.height), (0, band.height)],
                                     fill=255)
        img.paste(band, (0, 34), mask)
        draw.line([(0, 34 + band.height + 4), (band.width - 52, 34 + band.height + 4)], fill=ORANGE, width=8)
        _outlined(draw, (56, 34 + 14), badge, f, CREAM, 5, INK)
    else:  # seal: 중식당 도장 느낌
        f = font(132)
        tw = int(draw.textlength(name, font=f))
        x, y = 44, 36
        w, h = tw + 70, 190 if area else 170
        draw.rounded_rectangle((x + 8, y + 8, x + w + 8, y + h + 8), 22, fill=INK)
        draw.rounded_rectangle((x, y, x + w, y + h), 22, fill=CHILI, outline=CREAM, width=7)
        draw.rounded_rectangle((x + 14, y + 14, x + w - 14, y + h - 14), 14, outline=CREAM, width=3)
        if area:
            af = font(44)
            aw = draw.textlength(area, font=af)
            draw.text((x + (w - aw) / 2, y + 22), area, font=af, fill=ORANGE)
            draw.text((x + 35, y + 52), name, font=f, fill=CREAM)
        else:
            draw.text((x + 35, y + 22), name, font=f, fill=CREAM)


def _gradient_text(img: Image.Image, xy, text: str, f, top, bot, stroke: int) -> None:
    """위→아래 색이 바뀌는 글자 + 검정 테두리 + 그림자 (채널 썸네일 기본 가게 이름)."""
    x, y = xy
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).text((x, y), text, font=f, fill=255)
    bbox = mask.getbbox()
    if not bbox:
        return
    d = ImageDraw.Draw(img)
    d.text((x + 6, y + 7), text, font=f, fill=BLACK, stroke_width=stroke, stroke_fill=BLACK)
    d.text((x, y), text, font=f, fill=BLACK, stroke_width=stroke, stroke_fill=BLACK)
    grad = Image.new("RGB", img.size)
    gd = ImageDraw.Draw(grad)
    y0, y1 = bbox[1], bbox[3]
    for yy in range(y0, y1 + 1):
        t = (yy - y0) / max(1, y1 - y0)
        gd.line([(0, yy), (img.width, yy)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)))
    img.paste(grad, (0, 0), mask)


def shorts_title(name: str, size: tuple[int, int], out: Path) -> Path:
    """쇼츠 위쪽 흐린 배경에 얹을 큰 상호 (썸네일과 같은 주황~진홍 글자, 검정 테두리). 투명 PNG."""
    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    scale = w / 1080
    f, fs = _fit(draw, [name], int(w * 0.86), int(190 * scale))
    tw = draw.textlength(name, font=f)
    video_top = (h - w * 9 / 16) / 2          # 가운데 가로 영상의 위쪽 끝
    y = int(video_top / 2 - fs * 0.62)         # 위쪽 흐린 영역의 가운데
    _gradient_text(img, (int((w - tw) / 2), y), name, f, TITLE_TOP, TITLE_BOT, max(6, int(11 * scale)))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def compose_title(img: Image.Image, spec: dict) -> Image.Image:
    """2026-12-11 사용자가 고른 기본형: 위 가운데 큰 가게 이름, 아래 가운데 문구(흰색·노랑, 진홍 입체)."""
    shade = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shade)
    for y in range(H):
        top = max(0, 150 - int(y / (H * 0.32) * 150))
        bot = max(0, 190 - int((H - 1 - y) / (H * 0.45) * 190))
        sd.line([(0, y), (W, y)], fill=max(top, bot))
    img = Image.composite(Image.new("RGB", (W, H), BLACK), img, shade)
    draw = ImageDraw.Draw(img)

    badge = spec.get("badge", "").strip()
    if badge:
        tf, _ = _fit(draw, [badge], int(W * 0.9), 132)
        tw = draw.textlength(badge, font=tf)
        _gradient_text(img, (int((W - tw) / 2), 22), badge, tf, TITLE_TOP, TITLE_BOT, 9)

    lines = [l for l in spec["lines"] if l.strip()][:2]
    f, size = _fit(draw, lines, int(W * 0.9), 118)
    depth, gap = max(6, size // 14), int(size * 0.14)
    y = H - 40 - (len(lines) * size + (len(lines) - 1) * gap)
    for i, line in enumerate(lines):
        tw = draw.textlength(line, font=f)
        fill = YELLOW if i == spec.get("accent", 0) else WHITE
        _text3d(draw, (int((W - tw) / 2), y), line, f, fill, depth, shadow=TITLE_RED, ink=BLACK)
        y += size + gap
    return img


def compose(frame: Path, spec: dict, out: Path) -> Path:
    img = Image.open(frame).convert("RGB")
    scale = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - W) // 2, (img.height - H) // 2
    img = img.crop((left, top, left + W, top + H))
    img = ImageEnhance.Color(img).enhance(1.18)
    img = ImageEnhance.Contrast(img).enhance(1.08)
    if spec.get("badge_style", "title") == "title":
        img = compose_title(img, spec)
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(out, quality=92)
        return out

    pos = spec.get("position", "left")
    shade = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shade)
    for i in range(W if pos not in ("bottom", "center") else H):
        if pos == "left":
            a = max(0, 170 - int(i / (W * 0.55) * 170))
            sd.line([(i, 0), (i, H)], fill=a)
        elif pos == "right":
            a = max(0, 170 - int(i / (W * 0.55) * 170))
            sd.line([(W - 1 - i, 0), (W - 1 - i, H)], fill=a)
        else:  # bottom, center: 아래쪽을 어둡게
            a = max(0, 190 - int(i / (H * 0.55) * 190))
            sd.line([(0, H - 1 - i), (W, H - 1 - i)], fill=a)
    img = Image.composite(Image.new("RGB", (W, H), BLACK), img, shade)

    draw = ImageDraw.Draw(img)
    lines = [l for l in spec["lines"] if l.strip()][:2]
    wide = pos in ("bottom", "center")
    max_w = int(W * (0.9 if wide else 0.56))
    f, size = _fit(draw, lines, max_w, 150)
    depth = max(6, size // 14)
    gap = int(size * 0.18)
    block_h = len(lines) * size + (len(lines) - 1) * gap
    y = (H - block_h) // 2 + 30 if not wide else H - block_h - 50 - depth
    for i, line in enumerate(lines):
        tw = draw.textlength(line, font=f)
        x = {"left": 50, "right": W - 50 - tw - depth}.get(pos, (W - tw - depth) / 2)
        _text3d(draw, (int(x), y), line, f, ORANGE if i == spec.get("accent", 0) else CREAM, depth)
        y += size + gap

    badge = spec.get("badge", "").strip()
    if badge:
        draw_badge(img, badge, spec["badge_style"])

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


def styles(name: str, pick: int) -> Path:
    """고른 후보 하나를 가게 이름 디자인별로 그려 비교한다 (thumb_<N>_<스타일>.jpg)."""
    shoot = Shoot(name)
    thumbs = shoot.root / "out" / "thumbs"
    specs = json.loads((thumbs / "thumbs.json").read_text(encoding="utf-8"))
    spec = specs[pick - 1]
    clips = {c["id"]: c for c in shoot.load_manifest()["clips"]}
    frame = grab_best(shoot, clips[spec["clip"]], float(spec["time"]), thumbs / "frames" / f"full_{pick}.jpg")
    made = [compose(frame, {**spec, "badge_style": st}, thumbs / f"thumb_{pick}_{st}.jpg") for st in BADGE_STYLES]
    sheet = contact_sheet(made, thumbs / f"thumb_{pick}_styles.jpg")
    print(f"완료: {sheet}  ({', '.join(BADGE_STYLES)})")
    return sheet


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
        frame = grab_best(shoot, clips[spec["clip"]], float(spec["time"]), thumbs / "frames" / f"full_{i}.jpg")
        made.append(compose(frame, spec, thumbs / f"thumb_{i}.jpg"))
        print(f"후보 {i}: {' / '.join(spec['lines'])}  (클립 {spec['clip']} {spec['time']}초)  제목 예: {spec.get('title_idea', '')}")
    sheet = contact_sheet(made, thumbs / "thumbs_all.jpg")
    print(f"\n완료: {sheet}\n문구·장면을 바꾸려면 {spec_path.name} 을 고치고 --rerender")
    return sheet
