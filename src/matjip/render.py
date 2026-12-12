"""4단계: 대본·녹음·클립을 합쳐 자막이 들어간 영상을 만든다.

matjip render <이름> --part longform  → work/<이름>/out/longform.mp4 (1920x1080)
matjip render <이름> --part shorts    → work/<이름>/out/shorts.mp4   (1080x1920, 원본 4K에서 세로로 잘라냄)

문장마다:
- 화면: 대본이 정한 클립 구간에서 시작해 녹음 길이 + 여유만큼 사용
  (구간이 모자라면 같은 클립 안에서 앞으로 당기고, 그래도 모자라면 마지막 화면을 멈춰서 채움)
- 소리: 현장음은 작게 깔고, 그 위에 문장 녹음을 얹는다
- 자막: 아래쪽에 내레이션, 위쪽에 강조 자막(caption)
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .ingest import TONEMAP, hwaccel_candidates
from .workspace import Shoot, write_json

FPS = "30000/1001"
LEAD_IN = 0.15     # 화면이 바뀐 뒤 말이 시작되기까지(초)
TAIL = 0.35        # 말이 끝난 뒤 다음 화면까지(초)
AMBIENT = 0.28     # 내레이션 아래 현장음 크기
# 화면 위쪽 노란 강조 자막: 사용자가 촌스럽다고 해서 기본으로 끔(2026-12-11). 켜려면 MATJIP_TOP_CAPTION=1
TOP_CAPTION = os.getenv("MATJIP_TOP_CAPTION", "0") == "1"
SIZES = {"longform": (1920, 1080), "shorts": (1080, 1920)}


@dataclass
class Segment:
    n: int
    clip_id: str
    start: float          # 클립 안 시작(초)
    length: float         # 화면에 쓰는 길이(초)
    freeze: float         # 클립이 모자라 마지막 화면을 멈추는 길이(초)
    voice: Path | None
    voice_len: float
    text: str
    caption: str


def plan(lines: list[dict], voice: list[dict], clip_lengths: dict[str, float]) -> list[Segment]:
    segs = []
    for line, v in zip(lines, voice):
        found = v.get("found", False)
        vlen = float(v["duration"]) if found else 0.0
        want = max(vlen + LEAD_IN + TAIL, float(line["end"]) - float(line["start"]) if not found else 0.0, 1.5)
        total = clip_lengths[line["clip"]]
        start = float(line["start"])
        if start + want > total:
            start = max(0.0, total - want)
        length = min(want, total - start)
        segs.append(Segment(
            n=v["n"], clip_id=line["clip"], start=round(start, 3), length=round(length, 3),
            freeze=round(max(0.0, want - length), 3), voice=Path(v["file"]) if found else None,
            voice_len=vlen, text=line["text"], caption=line.get("caption", ""),
        ))
    return segs


def _fps_value(fps: str) -> float:
    num, _, den = fps.partition("/")
    return float(num) / float(den or 1)


def snap(segs: list[Segment], fps: str) -> None:
    """조각 길이를 프레임 단위로 맞춘다. 안 맞추면 조각마다 반 프레임씩 밀려 끝에서 자막·목소리가 화면보다 늦어진다."""
    f = _fps_value(fps)
    for s in segs:
        total = max(1, round((s.length + s.freeze) * f)) / f
        if total >= s.length:
            s.freeze = total - s.length
        else:
            s.length, s.freeze = total, 0.0


def _ts(t: float) -> str:
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass_subtitles(segs: list[Segment], part: str, font: str) -> str:
    w, h = SIZES[part]
    big = 1.0 if part == "longform" else 1.35
    # 내레이션 자막: 조금 크게 + 반투명 검정 상자 배경 (사용자 요청 2026-12-12)
    narr_size, cap_size = int(64 * big), int(84 * big)
    # 쇼츠는 아래쪽 약 20%를 제목·버튼이 가리므로 내레이션을 화면 70% 높이쯤에 둔다
    margin_v = 70 if part == "longform" else 470  # 쇼츠: 가운데 영상 바로 아래, 하단 20%(버튼 영역)보다 위
    cap_margin = 70 if part == "longform" else 300
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Narr,{font},{narr_size},&H00FFFFFF,&H00FFFFFF,&H70000000,&H70000000,1,0,0,0,100,100,0,0,3,14,0,2,80,80,{margin_v},1
Style: Cap,{font},{cap_size},&H0000E5FF,&H0000E5FF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,6,2,8,60,60,{cap_margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events, t = [], 0.0
    for s in segs:
        dur = s.length + s.freeze
        if s.voice:
            events.append(f"Dialogue: 0,{_ts(t + LEAD_IN)},{_ts(t + LEAD_IN + s.voice_len)},Narr,,0,0,0,,{_escape(s.text)}")
        if s.caption and TOP_CAPTION:
            events.append(f"Dialogue: 1,{_ts(t)},{_ts(t + dur)},Cap,,0,0,0,,{_escape(s.caption)}")
        t += dur
    return head + "\n".join(events) + "\n"


def _source_path(clip: dict, shoot: Shoot | None = None) -> Path:
    """원본 경로. 원본을 번호 폴더로 옮겼으면 그 폴더에서 같은 이름을 찾는다."""
    p = Path(clip.get("source", ""))
    if not p.is_file() and shoot and shoot.source_dir:
        alt = shoot.source_dir / p.name
        if alt.is_file():
            return alt
    return p


def _source_ok(clip: dict, shoot: Shoot | None = None) -> bool:
    return _source_path(clip, shoot).is_file()


def _source_for(clip: dict, shoot: Shoot, from_source: bool) -> tuple[Path, bool]:
    """원칙: 완성본은 항상 촬영 원본에서 바로 만든다 (원본이 없을 때만 분석용 1080p 사본)."""
    if from_source and _source_ok(clip, shoot):
        return _source_path(clip, shoot), True
    return shoot.clips_dir / clip["file"], False


def _height(c: dict) -> int:
    try:
        return min(int(v) for v in str(c.get("source_size", "0x0")).split("x"))
    except ValueError:
        return 0


def output_format(part: str, used: list[dict], res: str = "auto",
                  shoot: Shoot | None = None) -> tuple[tuple[int, int], str, bool]:
    """(가로, 세로), fps, 원본 사용 여부.

    원칙(사용자 지시): 촬영 원본 화질을 떨어뜨리지 않는다.
    - 해상도: 쓰는 원본 중 가장 큰 것에 맞춘다 (4K가 하나라도 있으면 4K, 작은 클립은 키움)
    - fps: 50fps 이상 원본이 하나라도 있으면 59.94fps
    - 쇼츠: 세로 화면 가운데에 가로 영상을 비율 그대로, 뒤는 흐린 배경. 4K 원본이면 2160x3840 캔버스
    """
    from_src = bool(used) and all(_source_ok(c, shoot) for c in used)
    hi_fps = any(float(c.get("source_fps") or 0) >= 50 for c in used) if from_src else False
    fps = "60000/1001" if hi_fps and res != "1080" else FPS
    tall = max((_height(c) for c in used), default=0) if from_src else 1080
    if part == "shorts":
        return ((2160, 3840) if tall >= 2160 and res != "1080" else SIZES["shorts"]), fps, True
    if res == "4k" or (res == "auto" and tall >= 2160):
        return (3840, 2160), fps, True
    return SIZES["longform"], fps, from_src


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")


SEG_ENCODERS = {
    "libx264": ["-c:v", "libx264", "-preset:v", "veryfast", "-crf:v", "14"],
    "h264_qsv": ["-c:v", "h264_qsv", "-preset:v", "medium", "-global_quality:v", "14", "-look_ahead:v", "0"],
}
FINAL_ENCODERS = {
    "libx264": ["-c:v", "libx264", "-preset:v", "medium", "-crf:v", "18"],
    "h264_qsv": ["-c:v", "h264_qsv", "-preset:v", "slow", "-global_quality:v", "18", "-look_ahead:v", "0"],
}


def _run_with_fallback(build, label: str, start: int = 0) -> int:
    """hwaccel_candidates() 순서대로 시도하고, 성공한 순번을 돌려준다(다음 조각은 거기서부터)."""
    cands = hwaccel_candidates()
    last = ""
    for i in range(start, len(cands)):
        r = subprocess.run(build(*cands[i]), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0:
            return i
        last = r.stderr.strip()[-600:]
    raise RuntimeError(f"{label} 실패: {last}")


def _segment_cmd(seg: Segment, src: Path, out: Path, part: str, ignore_rotation: bool,
                 hwaccel: str | None = None, encoder: str = "libx264",
                 size: tuple[int, int] | None = None, fps: str = FPS, hdr: bool = False) -> list[str]:
    w, h = size or SIZES[part]
    cmd = ["ffmpeg", "-y", "-v", "error"]
    if hwaccel:
        cmd += ["-hwaccel", hwaccel, "-hwaccel_output_format", hwaccel]
    if ignore_rotation:
        cmd += ["-display_rotation", "0"]
    cmd += ["-ss", f"{seg.start:.3f}", "-t", f"{seg.length:.3f}", "-i", str(src)]
    if part == "shorts":
        # 가로 화면을 자르지 않고 비율 그대로 가운데에, 뒤에는 같은 화면을 흐리게 크게 깐다 (사용자 요청 2026-12-12)
        # 배경은 작게 줄여 흐린 뒤 키워서 빠르게, 가운데 화면은 lanczos로 선명하게
        vf = (f"split=2[bgs][fgs];"
              f"[bgs]scale={w // 8}:{h // 8}:force_original_aspect_ratio=increase,crop={w // 8}:{h // 8},"
              f"boxblur=8:2,scale={w}:{h}:flags=bicubic,eq=brightness=-0.12[bg];"
              f"[fgs]scale={w}:-2:flags=lanczos[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
    else:
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=bicubic,"
              f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    if hdr:  # 아이폰 HDR 등은 원본 해상도 그대로 SDR로 톤매핑
        vf = TONEMAP + ",format=yuv420p," + vf
    if hwaccel:
        vf = "hwdownload,format=p010le|nv12," + vf
    vf += f",fps={fps},format={'nv12' if encoder.endswith('_qsv') else 'yuv420p'}"
    af = "aresample=48000,aformat=channel_layouts=stereo"
    # 끝 프레임을 조금 더 늘려 두고 프레임 수로 정확히 자른다
    vf += f",tpad=stop_mode=clone:stop_duration={seg.freeze + 0.1:.3f}"
    if seg.freeze > 0:
        af += f",apad=pad_dur={seg.freeze:.3f}"
    total = seg.length + seg.freeze
    frames = max(1, round(total * _fps_value(fps)))
    cmd += ["-vf", vf, "-af", af, "-frames:v", str(frames), "-t", f"{total:.4f}",
            *SEG_ENCODERS[encoder], "-c:a", "pcm_s16le", str(out)]
    return cmd


def _restaurant(shoot: Shoot) -> str:
    try:
        return json.loads(shoot.scenes_path.read_text(encoding="utf-8")).get("summary", {}).get("restaurant", "")
    except (FileNotFoundError, ValueError):
        return ""


def run(name: str, part: str = "longform", res: str = "auto") -> Path:
    shoot = Shoot(name)
    manifest = shoot.load_manifest()
    script = json.loads((shoot.root / "script.json").read_text(encoding="utf-8"))
    vpath = shoot.root / f"voice_{part}.json"
    if not vpath.exists():
        raise FileNotFoundError(f"{vpath.name} 이 없습니다. 먼저 `matjip voice` 를 실행하세요.")
    voice = json.loads(vpath.read_text(encoding="utf-8"))["lines"]
    clips = {c["id"]: c for c in manifest["clips"]}
    segs = plan(script[part], voice, {k: float(c["duration"]) for k, c in clips.items()})

    tmp = shoot.root / "tmp" / part
    tmp.mkdir(parents=True, exist_ok=True)
    out_dir = shoot.root / "out"
    out_dir.mkdir(exist_ok=True)

    size, fps, from_source = output_format(part, [clips[s.clip_id] for s in segs], res, shoot)
    snap(segs, fps)
    print(f"출력: {size[0]}x{size[1]}, {'59.94' if fps.startswith('60000') else '29.97'}fps, "
          f"{'원본에서 바로' if from_source else '원본이 없어 분석용 1080p 사본에서 (화질 낮음!)'}")

    # 1) 문장별 화면 조각
    parts, way = [], 0
    for s in segs:
        c = clips[s.clip_id]
        src, crop_src = _source_for(c, shoot, from_source)
        piece = tmp / f"{s.n:02d}.mkv"
        print(f"[{s.n}/{len(segs)}] 클립 {s.clip_id} {s.start:.1f}초부터 {s.length + s.freeze:.1f}초")
        rot = crop_src and c.get("ignore_rotation", False)
        way = _run_with_fallback(lambda a, e: _segment_cmd(s, src, piece, part, rot, a, e, size, fps,
                                                                crop_src and bool(c.get("hdr"))), f"{s.n}번 조각", way)
        parts.append(piece)
    listing = tmp / "list.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")

    # 2) 내레이션 배치: 문장마다 시작 시각만큼 늦춰서 섞는다
    inputs, delays, t = [], [], 0.0
    for s in segs:
        if s.voice:
            inputs += ["-i", str((shoot.root / s.voice).resolve())]
            ms = int(round((t + LEAD_IN) * 1000))
            delays.append(f"[{len(delays) + 1}:a]adelay={ms}|{ms}[n{len(delays)}]")
        t += s.length + s.freeze
    total = t

    # 3) 자막 파일
    font = os.getenv("MATJIP_FONT", "Malgun Gothic")
    ass = tmp / "subs.ass"
    ass.write_text(ass_subtitles(segs, part, font), encoding="utf-8")

    n = len(delays)
    narr_mix = "".join(f"[n{i}]" for i in range(n))
    graph = ";".join(delays + [
        f"{narr_mix}amix=inputs={n}:normalize=0,aformat=channel_layouts=stereo,apad[narr]" if n else "anullsrc[narr]",
        f"[0:a]volume={AMBIENT}[amb]",
        "[amb][narr]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95[a]",
    ])
    final = out_dir / f"{part}.mp4"

    # 쇼츠: 위쪽 흐린 배경에 큰 상호 (사용자 요청 2026-12-12)
    title_in, vchain = [], "[0:v]"
    store = shoot.episode().get("store") or _restaurant(shoot)
    if part == "shorts" and store:
        from .thumbnail import shorts_title
        png = shorts_title(store, size, tmp / "title.png")
        title_in = ["-i", png.name]
        vchain = f"[0:v][{1 + len(inputs) // 2}:v]overlay=0:0,"
    else:
        vchain = "[0:v]"

    def final_cmd(_accel, encoder):
        pix = "nv12" if encoder.endswith("_qsv") else "yuv420p"
        return ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "list.txt", *inputs, *title_in,
                "-filter_complex", graph + f";{vchain}subtitles=subs.ass,format={pix}[v]",
                "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}", *FINAL_ENCODERS[encoder],
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final.resolve())]

    # 자막 파일 경로를 상대 경로로 쓰기 위해 tmp 폴더에서 실행 (윈도우 경로 이스케이프 회피)
    cands = hwaccel_candidates()
    last = ""
    for accel, encoder in dict.fromkeys((None, e) for _, e in cands):
        r = subprocess.run(final_cmd(accel, encoder), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", cwd=tmp)
        if r.returncode == 0:
            print(f"최종 인코딩: {encoder}")
            break
        last = r.stderr.strip()[-600:]
    else:
        raise RuntimeError(f"최종 합치기 실패: {last}")
    write_json(out_dir / f"{part}_timeline.json", [s.__dict__ | {"voice": str(s.voice) if s.voice else None}
                                                    for s in segs])
    print(f"\n완료: {final} ({total:.1f}초)")
    return final
