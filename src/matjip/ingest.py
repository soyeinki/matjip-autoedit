"""2단계-1: 원본 클립을 촬영 순서대로 정렬하고 하나의 형식으로 맞춘다.

- 1920x1080, 29.97fps 고정(CFR), 8비트 H.264, AAC 48kHz 스테레오
- 회전 정보(90/180/270도)는 ffmpeg 자동 회전으로 반영
- 세로 클립은 흐린 배경을 깐 가로 화면으로 변환
- 아이폰 HDR(HLG/PQ)은 SDR(BT.709)로 톤매핑
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from .media import ClipInfo, find_clips, probe
from .workspace import Shoot, write_json

WIDTH, HEIGHT = 1920, 1080
FPS = "30000/1001"

TONEMAP = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
)


def video_filter(clip: ClipInfo, hw_frames: bool = False, out_pix: str = "yuv420p") -> str:
    """클립 하나에 쓸 ffmpeg filter_complex 문자열 (입력 [0:v] → 출력 [v]).

    hw_frames=True 면 그래픽 메모리의 디코딩 프레임을 먼저 일반 메모리로 내려받는다.
    """
    pre = f"[0:{clip.video_index}]"
    chain = []
    if hw_frames:
        chain += ["hwdownload", f"format={'p010le' if clip.bit_depth > 8 else 'nv12'}"]
    if clip.hdr:
        chain.append(TONEMAP)
    chain.append("format=yuv420p")
    head = pre + ",".join(chain)
    tail = f"fps={FPS},setsar=1,format={out_pix}[v]"
    if clip.vertical:
        return (
            f"{head},split=2[bgsrc][fgsrc];"
            f"[bgsrc]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={WIDTH}:{HEIGHT},boxblur=30:2,eq=brightness=-0.08[bg];"
            f"[fgsrc]scale=-2:{HEIGHT}[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{tail}"
        )
    return (
        f"{head},scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,{tail}"
    )


ENCODERS = {
    "libx264": ["-c:v", "libx264", "-preset:v", "veryfast", "-crf:v", "20"],
    "h264_qsv": ["-c:v", "h264_qsv", "-preset:v", "veryfast", "-global_quality:v", "21", "-look_ahead:v", "0"],
}


def ffmpeg_command(clip: ClipInfo, out: Path, hwaccel: str | None = None,
                   encoder: str = "libx264") -> list[str]:
    cmd = ["ffmpeg", "-y", "-v", "error"]
    if hwaccel:
        # 그래픽 칩으로 디코딩 → 필터 앞에서 일반 메모리로 내려받음 (회전·톤매핑·축소는 그대로)
        cmd += ["-hwaccel", hwaccel, "-hwaccel_output_format", hwaccel]
    if clip.ignore_rotation:
        # 잘못 붙은 회전 표시를 0으로 덮어써서, 자동 회전도 막고 출력 파일에도 표시가 남지 않게 한다
        # (-noautorotate 는 표시가 출력에 그대로 옮겨져 재생기가 다시 뒤집는다)
        cmd += ["-display_rotation", "0"]
    cmd += ["-i", str(clip.path)]
    if not clip.has_audio:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    out_pix = "nv12" if encoder.endswith("_qsv") else "yuv420p"
    cmd += ["-filter_complex", video_filter(clip, bool(hwaccel), out_pix), "-map", "[v]"]
    cmd += ["-map", "0:a:0"] if clip.has_audio else ["-map", "1:a:0", "-shortest"]
    cmd += [
        *ENCODERS[encoder],
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-map_metadata", "-1",
        str(out),
    ]
    return cmd


def hwaccel_candidates() -> list[tuple[str | None, str]]:
    """(디코딩 가속, 인코더) 시도 순서.

    MATJIP_HWACCEL=auto(기본): QSV 디코딩+QSV 인코딩 → QSV 디코딩+CPU 인코딩 → CPU만
    MATJIP_HWACCEL=qsv-decode: QSV 디코딩+CPU 인코딩 → CPU만
    MATJIP_HWACCEL=none: CPU만
    """
    mode = os.getenv("MATJIP_HWACCEL", "auto").lower()
    cpu = (None, "libx264")
    if mode in {"none", "cpu", "off"}:
        return [cpu]
    if mode == "qsv-decode":
        return [("qsv", "libx264"), cpu]
    return [("qsv", "h264_qsv"), ("qsv", "libx264"), cpu]


def convert(clip: ClipInfo, out: Path) -> str:
    """변환에 성공한 방식을 돌려준다."""
    last_error = ""
    for accel, encoder in hwaccel_candidates():
        result = subprocess.run(ffmpeg_command(clip, out, accel, encoder), capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
        if result.returncode == 0:
            return f"{accel or 'cpu'} 디코딩 + {encoder}"
        last_error = result.stderr.strip()[-500:]
        out.unlink(missing_ok=True)
    raise RuntimeError(f"{clip.path.name} 변환 실패: {last_error}")


def rotation_overrides(shoot: Shoot) -> dict[str, str]:
    """work/<이름>/rotation.json: {"파일이름(확장자 없이)": "ignore" | "flag"} 로 직접 지정."""
    path = shoot.root / "rotation.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def decide_rotation(clip: ClipInfo, overrides: dict[str, str]) -> str:
    """180도 표시가 붙은 클립의 처리 방식을 정하고 설명을 돌려준다."""
    if clip.rotation != 180:
        return ""
    choice = overrides.get(clip.path.stem)
    if choice in {"ignore", "flag"}:
        clip.ignore_rotation = choice == "ignore"
        return f"180도 표시 {'무시' if clip.ignore_rotation else '적용'} (rotation.json 지정)"
    if os.getenv("MATJIP_ROTATION_CHECK", "on").lower() in {"off", "0", "no"}:
        return "180도 표시 적용 (자동 확인 꺼짐)"
    from .orientation import flag_is_wrong

    clip.ignore_rotation, reason = flag_is_wrong(clip)
    return f"180도 표시 {'무시' if clip.ignore_rotation else '적용'} (자동 확인: {reason})"


def order_clips(clips: list[ClipInfo]) -> list[ClipInfo]:
    """촬영 시각 순서. 시각이 없으면 파일 이름 순서."""
    return sorted(clips, key=lambda c: (c.created or "~", c.path.name))


def _clear_stale(shoot: Shoot, keep: set[str]) -> None:
    """이번 목록에 없는 예전 변환 클립·프레임과, 목록이 바뀌어 맞지 않게 된 장면 분석을 지운다."""
    removed = False
    for f in shoot.clips_dir.glob("*.mp4"):
        if f.name not in keep:
            f.unlink()
            removed = True
    if shoot.frames_dir.exists():
        stems = {Path(k).stem for k in keep}
        for f in shoot.frames_dir.glob("*.jpg"):
            if f.stem.rsplit("_", 1)[0] not in stems:
                f.unlink()
                removed = True
    if removed:
        for f in (shoot.scenes_path, shoot.scenes_md_path):
            f.unlink(missing_ok=True)
        print("클립 목록이 바뀌어 예전 변환 파일과 장면 분석을 지웠습니다. analyze를 다시 실행하세요.")


def run(source: Path, name: str | None = None, force: bool = False,
        include_vertical: bool = False) -> Shoot:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg를 찾을 수 없습니다.")
    shoot = Shoot(name or source.resolve().name)
    shoot.clips_dir.mkdir(parents=True, exist_ok=True)
    clips = order_clips([probe(p) for p in find_clips(source)])
    if not include_vertical:
        skipped = [c for c in clips if c.vertical]
        clips = [c for c in clips if not c.vertical]
        for c in skipped:
            print(f"세로 영상이라 제외: {c.path.name} (포함하려면 --include-vertical)")
    if not clips:
        raise RuntimeError(f"{source} 에 쓸 수 있는 영상 파일이 없습니다.")
    planned = {f"{i:02d}_{c.path.stem}.mp4" for i, c in enumerate(clips, start=1)}
    _clear_stale(shoot, planned)
    overrides = rotation_overrides(shoot)
    previous = {}
    if shoot.manifest_path.exists():
        previous = {e["file"]: e for e in shoot.load_manifest()["clips"]}

    entries = []
    for i, clip in enumerate(clips, start=1):
        out = shoot.clips_dir / f"{i:02d}_{clip.path.stem}.mp4"
        label = f"[{i}/{len(clips)}] {clip.path.name} ({clip.device}, {clip.orientation}, {clip.duration:.1f}초)"
        prev = previous.get(out.name, {})
        if out.exists() and not force and "ignore_rotation" in prev and clip.path.stem not in overrides:
            clip.ignore_rotation = prev["ignore_rotation"]  # 이미 확인한 결과를 다시 쓴다
            note = ""
        else:
            note = decide_rotation(clip, overrides)
        if note:
            print(f"{label} - {note}")
            if out.exists() and prev.get("ignore_rotation") != clip.ignore_rotation:
                out.unlink()  # 방향 판단이 바뀌었으면 다시 변환
        if out.exists() and not force:
            print(f"{label} - 이미 변환됨, 건너뜀")
        else:
            start = time.time()
            used = convert(clip, out)
            print(f"{label} - 변환 완료 ({used}, {time.time() - start:.0f}초)")
        entries.append({
            "id": f"{i:02d}",
            "file": out.name,
            "source": str(clip.path.resolve()),
            "device": clip.device,
            "orientation": clip.orientation,
            "source_size": f"{clip.width}x{clip.height}",
            "source_fps": clip.fps,
            "hdr": clip.hdr,
            "rotation": clip.rotation,
            "ignore_rotation": clip.ignore_rotation,
            "duration": clip.duration,
            "created": clip.created,
        })

    write_json(shoot.manifest_path, {
        "name": shoot.name,
        "source": str(source.resolve()),
        "format": {"width": WIDTH, "height": HEIGHT, "fps": FPS},
        "clips": entries,
    })
    total = sum(e["duration"] for e in entries)
    print(f"\n완료: 클립 {len(entries)}개, 총 {total / 60:.1f}분 → {shoot.root}")
    return shoot
