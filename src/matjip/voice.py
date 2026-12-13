"""3단계-2: 녹음한 내레이션을 대본 문장별로 잘라 정리한다.

- Whisper로 받아 적고(단어별 시각), 쉼표 기준으로 말 덩어리를 만든다.
- 덩어리를 대본 문장과 맞춰 본다. 같은 문장을 여러 번 읽었으면 마지막으로 읽은 것을 쓴다.
- 문장별 오디오(lines/<part>_NN.wav, 음량 정리)와 voice_<part>.json(길이, 원문)을 만든다.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from .config import load_settings
from .workspace import Shoot, write_json

PAUSE = 0.6        # 이 이상 쉬면 말 덩어리를 나눈다(초)
MIN_SCORE = 0.55   # 대본 문장과 이만큼 비슷해야 같은 문장으로 본다
PAD_BEFORE, PAD_AFTER = 0.12, 0.25


@dataclass
class Chunk:
    start: float
    end: float
    text: str
    words: list[tuple[float, float, str]] = field(default_factory=list)


def norm(text: str) -> str:
    """비교용: 한글·숫자·영문만 남긴다. 숫자는 읽는 방식이 달라 빼고 비교한다."""
    return re.sub(r"[^가-힣a-zA-Z]", "", text)


def similarity(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _matched(a: str, b: str) -> int:
    """두 글의 공통 글자 수 (순서 유지)."""
    a, b = norm(a), norm(b)
    return sum(m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())


def chunks_from_words(words: list[tuple[float, float, str]]) -> list[Chunk]:
    out: list[Chunk] = []
    for start, end, word in words:
        if out and start - out[-1].end < PAUSE:
            out[-1].end = end
            out[-1].text += word
            out[-1].words.append((start, end, word))
        else:
            out.append(Chunk(start, end, word.strip(), [(start, end, word)]))
    return out


def _split(words: list[tuple[float, float, str]], first: str, second: str):
    """쉬지 않고 이어 읽은 두 문장을 단어 경계에서 나눈다. (앞 끝, 뒤 시작, 앞 점수, 뒤 점수)"""
    best = None
    for k in range(1, len(words)):
        a = similarity("".join(w[2] for w in words[:k]), first)
        b = similarity("".join(w[2] for w in words[k:]), second)
        # 두 문장 점수 합이 가장 큰 곳. 단어 사이에 숨 쉰 틈이 있으면 조금 더 쳐준다.
        gap = max(0.0, words[k][0] - words[k - 1][1])
        rank = a + b + 0.2 * min(gap, 0.5)
        if best is None or rank > best[4]:
            best = (words[k - 1][1], words[k][0], a, b, rank)
    return best


def _fill_run_on(lines: list[str], chunks: list[Chunk], spans: list) -> None:
    """못 찾은 문장이 바로 앞(또는 뒤) 문장과 한 덩어리로 붙어 읽혔으면 단어 시각으로 나눈다."""
    for i, span in enumerate(spans):
        if span is not None:
            continue
        for j, first, second in ((i - 1, i - 1, i), (i + 1, i, i + 1)):
            if not 0 <= j < len(spans) or spans[j] is None:
                continue
            _, s, e = spans[j]
            words = [w for c in chunks[s:e] for w in c.words]
            got = _split(words, lines[first], lines[second])
            if got is None or min(got[2], got[3]) < MIN_SCORE:
                continue
            a_end, b_start = got[0], got[1]
            start, end = chunks[s].start, chunks[e - 1].end
            if j < i:
                spans[j] = ((start, a_end, round(got[2], 2)), s, e)
                spans[i] = ((b_start, end, round(got[3], 2)), s, e)
            else:
                spans[i] = ((start, a_end, round(got[2], 2)), s, e)
                spans[j] = ((b_start, end, round(got[3], 2)), s, e)
            break


def align(lines: list[str], chunks: list[Chunk], max_join: int = 4) -> list[tuple[float, float, float] | None]:
    """문장마다 (시작, 끝, 점수). 못 찾은 문장은 None.

    앞 문장보다 뒤에서만 찾고, 비슷한 점수면 더 나중에 읽은 것(다시 읽은 것)을 고른다.
    """
    result: list = []
    floor = 0  # 다음 문장은 이 덩어리부터 찾는다
    for i, line in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        best: tuple[float, int, int] | None = None
        cands = []
        for s in range(floor, len(chunks)):
            for n in range(1, max_join + 1):
                if s + n > len(chunks):
                    break
                text = "".join(c.text for c in chunks[s:s + n])
                score = similarity(text, line)
                cands.append((score, s, s + n))
                if best is None or score > best[0]:
                    best = (score, s, s + n)
        if best is None or best[0] < MIN_SCORE:
            result.append(None)
            continue
        # 다시 읽은 경우: 점수가 거의 같은 후보 중 가장 늦은 것. 단, 다음 문장을 처음 읽기 전까지만.
        limit = len(chunks)
        if nxt:
            for s in range(best[1] + 1, len(chunks)):
                if similarity(chunks[s].text, nxt) >= MIN_SCORE or similarity(
                        "".join(c.text for c in chunks[s:s + 2]), nxt) >= MIN_SCORE + 0.1:
                    limit = s
                    break
        pick = max((c for c in cands if c[0] >= best[0] - 0.08 and c[2] <= limit),
                   key=lambda c: (c[1], c[0]), default=best)
        score, s, e = pick
        result.append(((chunks[s].start, chunks[e - 1].end, round(score, 2)), s, e))
        floor = e
    _fill_run_on(lines, chunks, result)
    return [r[0] if r else None for r in result]


def align_words(lines: list[str], words: list[tuple[float, float, str]],
                retake_bonus: float = 0.02) -> list[tuple[float, float, float] | None]:
    """단어 단위로 대본 전체를 순서대로 맞춘다 (쉼 없이 이어 읽어도 됨).

    문장마다 연속한 단어 구간 하나를 고르고, 구간들은 대본 순서대로 겹치지 않는다.
    구간 밖 단어(잡담, 덧붙인 말, 앞서 실수한 읽기)는 건너뛴다. 전체 유사도 합이 최대가 되도록
    동적 계획법으로 고르며, 같은 문장을 다시 읽었으면 뒤쪽(마지막으로 읽은 것)을 조금 더 쳐준다.
    """
    toks = [norm(w[2]) for w in words]
    W, N = len(words), len(lines)
    targets = [norm(l) for l in lines]
    NEG = float("-inf")
    # best[i][j]: 앞 i문장을 단어 j개 안에서 맞췄을 때 최고 점수, back 에 선택 기록
    best = [[0.0] * (W + 1)] + [[NEG] * (W + 1) for _ in range(N)]
    back: list[list[tuple | None]] = [[None] * (W + 1) for _ in range(N + 1)]
    for i in range(1, N + 1):
        tgt = targets[i - 1]
        L = max(1, len(tgt))
        sm = SequenceMatcher(None, "", tgt, autojunk=False)
        row, prev = best[i], best[i - 1]
        for j in range(W + 1):
            # 1) 이 문장을 못 찾은 것으로 두거나 2) j번째 단어를 건너뜀
            cand, how = prev[j], ("skip_line",)
            if j > 0 and row[j - 1] > cand:
                cand, how = row[j - 1], ("skip_word",)
            # 3) 문장 i 를 words[a:j] 에 맞춤
            span = ""
            for a in range(j - 1, -1, -1):
                span = toks[a] + span
                if len(span) > L * 1.8 + 4:
                    break
                if len(span) < L * 0.5 or prev[a] == NEG:
                    continue
                sm.set_seq1(span)
                if sm.quick_ratio() < MIN_SCORE:
                    continue
                r = sm.ratio()
                if r < MIN_SCORE:
                    continue
                score = prev[a] + r + retake_bonus * (a / max(1, W))
                if score > cand:
                    cand, how = score, ("take", a, round(r, 2))
            row[j], back[i][j] = cand, how
    # 되짚기
    spans: list[tuple[int, int, float] | None] = [None] * N
    i, j = N, W
    while i > 0:
        how = back[i][j]
        if how is None or how[0] == "skip_line":
            i -= 1
        elif how[0] == "skip_word":
            j -= 1
        else:
            a, r = how[1], how[2]
            spans[i - 1] = (a, j, r)
            i, j = i - 1, a
    # 유사도만 보면 문장 끝의 바꿔 읽은 말("예술입니다")이 잘려 나가기 쉽다.
    # 쉬지 않고 이어진 뒤쪽 단어는 다음 문장 시작 전까지 이 문장에 붙인다 (덧붙인 말도 앞 문장 끝에 붙음).
    found = [k for k, sp in enumerate(spans) if sp]
    for n, k in enumerate(found):
        a, b, r = spans[k]
        limit = spans[found[n + 1]][0] if n + 1 < len(found) else W
        while b < limit and words[b][0] - words[b - 1][1] < PAUSE:
            b += 1
        if n == 0:
            while a > 0 and words[a][0] - words[a - 1][1] < PAUSE:
                a -= 1
        spans[k] = (a, b, r)
    # 붙어 있는 두 문장의 경계는 경계 근처에서 '두 문장 점수 합 + 숨 쉰 틈'이 가장 좋은 곳으로 다시 고른다
    # (받아쓰기 오류로 다음 문장 첫 단어가 앞 문장 끝에 붙는 경우 등)
    for n in range(len(found) - 1):
        k1, k2 = found[n], found[n + 1]
        a1, b1, r1 = spans[k1]
        a2, b2, r2 = spans[k2]
        if b1 != a2:
            continue
        best_cut, best_rank, base = b1, None, None
        # 지금 경계(덧붙인 말은 앞 문장에)를 먼저 넣고, 확실히 더 나은 곳이 있을 때만 옮긴다
        cuts = [b1] + [c for c in range(max(a1 + 1, b1 - 6), min(b2 - 1, b1 + 6) + 1) if c != b1]
        for cut in cuts:
            sx, sy = "".join(w[2] for w in words[a1:cut]), "".join(w[2] for w in words[cut:b2])
            x, y = similarity(sx, lines[k1]), similarity(sy, lines[k2])
            gap = max(0.0, words[cut][0] - words[cut - 1][1])
            rank = _matched(sx, lines[k1]) + _matched(sy, lines[k2]) + 0.5 * (x + y) + 2 * min(gap, 0.5)
            if base is None:
                base = rank
                best_cut, best_rank, nr1, nr2 = cut, rank, round(x, 2), round(y, 2)
            elif rank > best_rank and rank > base + 0.5:
                best_cut, best_rank, nr1, nr2 = cut, rank, round(x, 2), round(y, 2)
        if best_rank is not None:
            spans[k1], spans[k2] = (a1, best_cut, nr1), (best_cut, b2, nr2)
    return [(words[a][0], words[b - 1][1], r) if sp else None
            for sp, (a, b, r) in ((sp, sp or (0, 1, 0)) for sp in spans)]


def transcribe(audio: Path) -> list[tuple[float, float, str]]:
    from faster_whisper import WhisperModel

    settings = load_settings()
    model = WhisperModel(settings.whisper_model, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(audio), language="ko", word_timestamps=True, vad_filter=True)
    words = []
    for seg in segments:
        for w in seg.words or []:
            words.append((w.start, w.end, w.word))
    return words


def cut_line(audio: Path, start: float, end: float, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, start - PAD_BEFORE):.3f}",
         "-to", f"{end + PAD_AFTER:.3f}", "-i", str(audio),
         "-af", "highpass=f=80,afade=t=in:d=0.03,areverse,afade=t=in:d=0.08,areverse,"
                "loudnorm=I=-16:TP=-1.5:LRA=11",
         "-ar", "48000", "-ac", "1", str(out)],
        check=True,
    )


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return round(float(out.strip()), 2)


def run(name: str, audio: Path, part: str = "longform") -> Path:
    shoot = Shoot(name)
    script_path = shoot.root / "script.json"
    if not script_path.exists():
        raise FileNotFoundError("script.json 이 없습니다. 먼저 `matjip script` 를 실행하세요.")
    lines = json.loads(script_path.read_text(encoding="utf-8"))[part]
    texts = [l["text"] for l in lines]

    tpath = shoot.root / f"transcript_{part}.json"
    cached = json.loads(tpath.read_text(encoding="utf-8")) if tpath.exists() else None
    stamp = {"audio": str(audio.resolve()), "size": audio.stat().st_size}
    if isinstance(cached, dict) and cached.get("source") == stamp:
        print(f"이전에 받아 적은 결과를 다시 씀: {tpath.name}")
        words = [tuple(w) for w in cached["words"]]
    else:
        print(f"받아 적는 중: {audio.name} (Whisper {load_settings().whisper_model}, CPU)")
        words = transcribe(audio)
    chunks = chunks_from_words(words)
    write_json(tpath, {"source": stamp, "words": [list(w) for w in words],
                       "chunks": [{"start": c.start, "end": c.end, "text": c.text} for c in chunks]})
    # 단어 단위 전체 맞춤 (쉼 없이 이어 읽어도 문장별로 나뉨)
    matches = align_words(texts, words)

    entries, missing = [], []
    for n, (line, m) in enumerate(zip(lines, matches), start=1):
        if m is None:
            missing.append(n)
            entries.append({"n": n, "text": line["text"], "found": False})
            continue
        start, end, score = m
        out = shoot.root / "lines" / f"{part}_{n:02d}.wav"
        cut_line(audio, start, end, out)
        spoken = "".join(w for ws, we, w in words if ws >= start - 0.05 and we <= end + 0.05).strip()
        entries.append({"n": n, "text": line["text"], "found": True, "score": score, "spoken": spoken,
                        "source_start": round(start, 2), "source_end": round(end, 2),
                        "file": str(out.relative_to(shoot.root)), "duration": duration(out)})

    path = shoot.root / f"voice_{part}.json"
    write_json(path, {"part": part, "audio": str(audio.resolve()), "lines": entries})
    found = [e for e in entries if e["found"]]
    print(f"\n문장 {len(lines)}개 중 {len(found)}개 찾음, 총 {sum(e['duration'] for e in found):.1f}초")
    low = [e["n"] for e in found if e["score"] < 0.75]
    if low:
        print(f"확인 권장(대본과 조금 다르게 들림): {low}")
    if missing:
        print(f"못 찾은 문장: {missing} → 이 문장만 따로 녹음해 다시 실행하세요")
    try:  # 녹음할 때마다 운영자 말투를 배워 다음 대본에 반영 (실패해도 녹음 정리는 그대로)
        from . import style
        style.learn(name)
    except Exception as exc:
        print(f"말투 학습 건너뜀: {exc}")
    return path
