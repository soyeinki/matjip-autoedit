"""영상(에피소드)마다 번호 폴더를 만들어 관리한다.

폴더 이름: 촬영날짜(YYYYMMDD)_번호(네 자리)_상호  예) 20260705_0001_유가장

matjip new --store 유가장 [--area 여주]
  1) 받은 영상 폴더(MATJIP_INBOX, 기본 D:\\클로드\\촬영원본) 바로 아래에 있는 영상·녹음 파일을
     촬영원본\\<폴더 이름>\\ 로 옮긴다 (지우지 않음)
  2) work\\<폴더 이름>\\ 를 만들고 episode.json 에 정보를 적는다
  이후 명령은 번호만 써도 된다:  matjip ingest 2 / matjip analyze 2 / …
matjip list  → 지금까지 영상 목록과 진행 단계
"""

from __future__ import annotations

import os
import re
import shutil
from datetime import date
from pathlib import Path

from .media import VIDEO_EXTS, find_clips, probe
from .workspace import Shoot, work_root, write_json

AUDIO_EXTS = {".m4a", ".wav", ".mp3", ".aac"}
SEQ = re.compile(r"^\d{8}_(\d{4})_")


def inbox_dir(inbox: Path | None = None) -> Path:
    return Path(inbox or os.getenv("MATJIP_INBOX", r"D:\클로드\촬영원본"))


def next_seq(*folders: Path) -> int:
    nums = [int(m.group(1)) for f in folders if f.exists() for p in f.iterdir()
            if p.is_dir() and (m := SEQ.match(p.name))]
    return max(nums, default=0) + 1


def safe(text: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "", text.strip())


def shoot_date(videos: list[Path]) -> str:
    days = []
    for v in videos:
        try:
            created = probe(v).created
        except Exception:
            created = None
        if created:
            days.append(created[:10])
    return min(days) if days else date.today().isoformat()


def new(store: str, area: str = "", inbox: Path | None = None, when: str | None = None) -> str:
    box = inbox_dir(inbox)
    if not box.is_dir():
        raise FileNotFoundError(f"받은 영상 폴더가 없습니다: {box} (.env 의 MATJIP_INBOX 확인)")
    videos = find_clips(box)
    audios = sorted(p for p in box.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS)
    if not videos:
        raise FileNotFoundError(f"{box} 바로 아래에 새 영상이 없습니다.")
    seq = next_seq(box, work_root())
    day = (when or shoot_date(videos)).replace("-", "")
    name = f"{day}_{seq:04d}_{safe(store)}"
    dest = box / name
    dest.mkdir()
    for f in videos + audios:
        shutil.move(str(f), str(dest / f.name))
    shoot = Shoot(name)
    shoot.root.mkdir(parents=True, exist_ok=True)
    write_json(shoot.episode_path, {"seq": seq, "name": name, "area": area, "store": store,
                                    "date": day, "source_dir": str(dest.resolve())})
    memo = shoot.root / "memo.md"
    if not memo.exists():
        memo.write_text(f"# {(area + ' ') if area else ''}{store} 맛 메모\n\n- \n", encoding="utf-8")
    print(f"새 영상 {seq}번: {name}\n  원본 {len(videos)}개, 녹음 {len(audios)}개 → {dest}\n"
          f"  다음: matjip ingest {seq}")
    return name


def find_audio(shoot: Shoot, part: str) -> Path:
    """원본 폴더에서 녹음 파일 찾기: 이름에 '쇼츠/shorts' 가 있으면 쇼츠, 아니면 본편."""
    src = shoot.source_dir
    if not src or not src.is_dir():
        raise FileNotFoundError("녹음 파일 경로를 직접 지정하세요.")
    audios = [p for p in src.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS]
    is_short = lambda p: any(k in p.stem.lower() for k in ("쇼츠", "shorts", "short"))
    pick = [p for p in audios if is_short(p) == (part == "shorts")]
    if len(pick) != 1:
        raise FileNotFoundError(f"{src} 에서 {part} 녹음을 하나로 정하지 못했습니다: {[p.name for p in pick]}")
    return pick[0]


def stage(shoot: Shoot) -> str:
    r = shoot.root
    steps = [("업로드 준비", (r / "out" / "thumbnail.jpg").exists() or (r / "out" / "thumbs").exists()),
             ("렌더", (r / "out" / "longform.mp4").exists()), ("녹음", (r / "voice_longform.json").exists()),
             ("대본", (r / "script.json").exists()), ("분석", shoot.scenes_path.exists()),
             ("가져오기", shoot.manifest_path.exists())]
    return next((n for n, ok in steps if ok), "시작 전")


def list_() -> list[str]:
    root = work_root()
    names = sorted((p.name for p in root.iterdir() if p.is_dir() and SEQ.match(p.name)),
                   key=lambda n: SEQ.match(n).group(1)) if root.exists() else []
    for n in names:
        print(f"{n:<40} {stage(Shoot(n))}")
    if not names:
        print("아직 번호 붙은 영상이 없습니다. matjip new --store 상호")
    return names
