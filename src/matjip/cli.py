"""명령줄 진입점: `matjip doctor`, `matjip probe <폴더>`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import doctor
from .media import find_clips, probe


def _probe(folder: Path) -> int:
    clips = find_clips(folder)
    if not clips:
        print(f"{folder} 에 영상 파일이 없습니다.")
        return 1
    print(f"{'파일':<28} {'기기':<6} {'해상도':<11} {'fps':>6} {'길이(초)':>8} {'방향':<3} HDR")
    total = 0.0
    for path in clips:
        c = probe(path)
        total += c.duration
        print(f"{path.name[:28]:<28} {c.device:<6} {c.width}x{c.height:<6} {c.fps:>6} {c.duration:>8} {c.orientation:<3} {'예' if c.hdr else '-'}")
    print(f"\n클립 {len(clips)}개, 총 {total / 60:.1f}분")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # 윈도우 콘솔 한글 깨짐 방지
    parser = argparse.ArgumentParser(prog="matjip", description="맛집 유튜브 자동편집")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="설치 환경 점검")
    p = sub.add_parser("probe", help="촬영 폴더의 클립 정보 보기")
    p.add_argument("folder", type=Path)
    args = parser.parse_args(argv)

    if args.command == "doctor":
        return doctor.run()
    if args.command == "probe":
        return _probe(args.folder)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
