"""명령줄 진입점: doctor, probe, ingest, analyze, script, voice, render."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import analyze, doctor, episodes, ingest, render, script, thumbnail, voice
from .media import find_clips, probe
from .workspace import Shoot


def _probe(folder: Path) -> int:
    clips = find_clips(folder)
    if not clips:
        print(f"{folder} 에 영상 파일이 없습니다.")
        return 1
    print(f"{'파일':<28} {'기기':<6} {'해상도':<11} {'fps':>6} {'길이(초)':>8} {'방향':<3} {'회전':>4} 비트 HDR")
    total = 0.0
    for path in clips:
        c = probe(path)
        total += c.duration
        print(f"{path.name[:28]:<28} {c.device:<6} {c.width}x{c.height:<6} {c.fps:>6} {c.duration:>8} {c.orientation:<3} {c.rotation:>4} {c.bit_depth:>3} {'예' if c.hdr else '-'}")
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
    n = sub.add_parser("new", help="새로 받은 영상을 번호 폴더로 정리 (YYYYMMDD_0001_상호)")
    n.add_argument("--store", required=True, help="상호 (예: 유가장)")
    n.add_argument("--area", default="", help="지역 (예: 여주, 폴더 이름엔 안 들어감)")
    n.add_argument("--inbox", type=Path, help="받은 영상 폴더 (기본: .env 의 MATJIP_INBOX)")
    n.add_argument("--date", help="촬영 날짜 YYYY-MM-DD (기본: 영상 정보에서)")
    sub.add_parser("list", help="지금까지 영상 목록과 진행 단계")
    i = sub.add_parser("ingest", help="원본 클립을 촬영 순서로 정렬하고 분석용 1080p 사본을 만듦")
    i.add_argument("folder", help="영상 번호(예: 2) 또는 촬영 원본 폴더")
    i.add_argument("--name", help="작업 이름 (기본: 폴더 이름)")
    i.add_argument("--force", action="store_true", help="이미 변환한 클립도 다시 변환")
    i.add_argument("--include-vertical", action="store_true", help="세로 영상도 포함 (기본은 제외)")
    a = sub.add_parser("analyze", help="Claude로 장면 목록 만들기")
    a.add_argument("name", help="ingest 때 쓴 작업 이름")
    a.add_argument("--force", action="store_true", help="이미 분석한 클립도 다시 분석")
    sc = sub.add_parser("script", help="장면 목록과 맛 메모로 내레이션 대본 만들기")
    sc.add_argument("name", help="작업 이름")
    sc.add_argument("--memo", type=Path, help="맛 메모 파일 (기본: work/<이름>/memo.md)")
    vo = sub.add_parser("voice", help="녹음한 내레이션을 대본 문장별로 잘라 정리")
    vo.add_argument("name", help="작업 이름")
    vo.add_argument("audio", type=Path, nargs="?", help="녹음 파일 (생략하면 원본 폴더에서 찾음)")
    vo.add_argument("--part", choices=["longform", "shorts"], default="longform", help="본편 또는 쇼츠")
    re_ = sub.add_parser("render", help="대본·녹음·클립을 합쳐 자막 넣은 영상 만들기")
    re_.add_argument("name", help="작업 이름")
    re_.add_argument("--part", choices=["longform", "shorts"], default="longform", help="본편 또는 쇼츠")
    re_.add_argument("--res", choices=["auto", "4k", "1080"], default="auto",
                     help="본편 해상도 (auto: 원본이 4K면 4K)")
    st = sub.add_parser("style", help="운영자 말투 보기 / 영상 녹음으로 다시 학습")
    st.add_argument("name", nargs="?", help="다시 학습할 영상 (생략하면 지금까지 배운 말투 보기)")
    th = sub.add_parser("thumbnail", help="썸네일 후보 만들기")
    th.add_argument("name", help="작업 이름")
    th.add_argument("--rerender", action="store_true", help="thumbs.json 을 고친 뒤 그림만 다시 만들기")
    th.add_argument("--styles", type=int, metavar="N", help="N번 후보를 가게 이름 디자인별로 그려 비교")
    args = parser.parse_args(argv)

    if args.command == "doctor":
        return doctor.run()
    if args.command == "probe":
        return _probe(args.folder)
    if args.command == "new":
        episodes.new(args.store, args.area, args.inbox, args.date)
        return 0
    if args.command == "list":
        episodes.list_()
        return 0
    if args.command == "ingest":
        folder, name = Path(args.folder), args.name
        if not folder.is_dir():
            shoot = Shoot(args.folder)
            if not shoot.source_dir:
                raise SystemExit(f"{args.folder}: 폴더도, 번호 붙은 영상도 아닙니다.")
            folder, name = shoot.source_dir, shoot.name
        ingest.run(folder, name, args.force, args.include_vertical)
        return 0
    if args.command == "analyze":
        analyze.run(args.name, args.force)
        return 0
    if args.command == "script":
        script.run(args.name, args.memo)
        return 0
    if args.command == "voice":
        audio = args.audio or episodes.find_audio(Shoot(args.name), args.part)
        voice.run(args.name, audio, args.part)
        return 0
    if args.command == "render":
        render.run(args.name, args.part, args.res)
        return 0
    if args.command == "style":
        from . import style
        style.learn(args.name) if args.name else style.show()
        return 0
    if args.command == "thumbnail":
        if args.styles:
            thumbnail.styles(args.name, args.styles)
        else:
            thumbnail.run(args.name, args.rerender)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
