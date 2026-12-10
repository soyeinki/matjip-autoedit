"""1단계 환경 점검: 필요한 도구가 모두 준비됐는지 확인한다."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time

from .config import load_settings

OK, FAIL = "[OK]  ", "[실패]"


def _check(name: str, fn) -> bool:
    try:
        detail = fn()
        print(f"{OK} {name}: {detail}")
        return True
    except Exception as exc:  # noqa: BLE001 - 점검 결과를 사람에게 보여주기 위함
        print(f"{FAIL} {name}: {exc}")
        return False


def _python() -> str:
    if sys.version_info < (3, 11):
        raise RuntimeError(f"파이썬 3.11 이상 필요 (현재 {sys.version.split()[0]})")
    return sys.version.split()[0]


def _ffmpeg() -> str:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise RuntimeError(f"{tool}가 PATH에 없습니다")
    first = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.splitlines()[0]
    return first


def _whisper() -> str:
    from faster_whisper import WhisperModel

    start = time.time()
    WhisperModel("tiny", device="cpu", compute_type="int8")
    return f"faster-whisper 로드 성공 ({time.time() - start:.1f}초, 실제 작업은 '{load_settings().whisper_model}' 모델 사용)"


def _claude() -> str:
    from .llm import ask

    reply = ask("한 단어로만 답해: 김치찌개는 한식이야? (예/아니오)", max_tokens=200)
    return f"{load_settings().model} 응답: {reply.strip()[:30]}"


def run() -> int:
    load_settings()  # .env와 기본 환경 변수를 먼저 불러온다
    print("맛집 자동편집 환경 점검\n")
    results = [
        _check("파이썬", _python),
        _check("ffmpeg", _ffmpeg),
        _check("음성 인식(Whisper)", _whisper),
        _check("Claude API", _claude),
    ]
    print()
    if all(results):
        print("모두 준비됐어요. 다음 단계로 넘어가도 됩니다.")
        return 0
    print("실패한 항목을 README의 설치 가이드대로 고친 뒤 다시 실행하세요.")
    return 1
