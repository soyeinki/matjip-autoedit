from matjip.voice import Chunk, align, chunks_from_words, similarity

LINES = ["오늘은 여주 유가장에 왔어요.", "저희 부부 짬뽕 1등 집이에요.", "벌써 열다섯 번 넘게 왔어요."]


def test_chunks_split_on_pause():
    words = [(0.0, 0.4, "오늘은"), (0.5, 0.9, " 여주"), (2.0, 2.5, " 저희")]
    chunks = chunks_from_words(words)
    assert [c.text for c in chunks] == ["오늘은 여주", "저희"]


def test_similarity_ignores_punctuation_and_digits():
    assert similarity("저희 부부 짬뽕 일등 집이에요", "저희 부부 짬뽕 1등 집이에요.") > 0.85


def test_align_keeps_last_retake_and_skips_noise():
    chunks = [
        Chunk(0, 2, "오늘은 여주 유가장에 왔어"),       # 실수
        Chunk(3, 5, "아 다시"),                       # 잡음
        Chunk(6, 8, "오늘은 여주 유가장에 왔어요"),     # 다시 읽기 → 이걸 써야 함
        Chunk(9, 10, "저희 부부 짬뽕"),                # 문장 중간에 쉼
        Chunk(10.7, 12, "일등 집이에요"),
        Chunk(13, 15, "벌써 열다섯 번 넘게 왔어요"),
    ]
    m = align(LINES, chunks)
    assert m[0][:2] == (6, 8)
    assert m[1][:2] == (9, 12)
    assert m[2][:2] == (13, 15)


def test_align_reports_missing_line():
    chunks = [Chunk(0, 2, "오늘은 여주 유가장에 왔어요"), Chunk(3, 5, "벌써 열다섯 번 넘게 왔어요")]
    m = align(LINES, chunks)
    assert m[1] is None and m[2][:2] == (3, 5)


def test_align_splits_run_on_sentences_by_word_time():
    lines = ["맵기 단계가 여섯 개나 돼요.", "아내는 이단계, 저는 일단계예요.", "국물이 깔끔해요."]
    words = [(0.0, 0.4, "맵기"), (0.45, 0.9, " 단계가"), (0.95, 1.3, " 여섯"), (1.35, 1.6, " 개나"),
             (1.65, 2.0, " 돼요"), (2.2, 2.6, " 아내는"), (2.65, 3.0, " 이단계"), (3.05, 3.3, " 저는"),
             (3.35, 3.9, " 일단계예요"), (5.0, 5.5, " 국물이"), (5.55, 6.0, " 깔끔해요")]
    m = align(lines, chunks_from_words(words))
    assert m[0][:2] == (0.0, 2.0)
    assert m[1][:2] == (2.2, 3.9)
    assert m[2][:2] == (5.0, 6.0)


def test_split_point_prefers_sum_and_breath_gap():
    # 실제 녹음: '아내는'을 '안에는'으로 받아 적고, '돼요' 뒤에 0.46초 틈
    lines = ["맵기 단계가 여섯 개나 돼요.", "아내는 2단계, 저는 1단계예요."]
    words = [(16.57, 17.4, "맵기"), (17.47, 18.0, " 단계가"), (18.01, 19.89, " 6개나"), (19.89, 19.89, " 돼요"),
             (20.35, 21.05, " 안에는"), (21.05, 21.9, " 2단계,"), (21.93, 22.2, " 저는"), (22.25, 23.65, " 1단계에요")]
    m = align(lines, chunks_from_words(words))
    assert m[0][:2] == (16.57, 19.89)
    assert m[1][:2] == (20.35, 23.65)


def _words(text_times):
    out, t = [], 0.0
    for item in text_times:
        if isinstance(item, (int, float)):
            t += item          # 쉼
            continue
        for w in item.split():
            out.append((round(t, 2), round(t + 0.3, 2), " " + w))
            t += 0.35
    return out


def test_align_words_run_on_many_sentences_with_rephrasing():
    from matjip.voice import align_words
    lines = ["오늘은 여주 유가장에 왔어요.", "반찬부터 간이 정말 완벽해요.", "다음은 닭조림, 양념이 반짝반짝 윤기가 돌아요.",
             "이것도 간이 딱 맞아요.", "그리고 수육. 이건 진짜 미쳤어요."]
    # 쉼 없이 이어 읽고, 말투를 바꾸고, 중간에 덧붙인 말이 있음
    words = _words(["오늘은 여주 유가장에 왔습니다 반찬부터 간이 정말 완벽합니다 다음은 닭조림 양념이 반짝반짝 윤기가 돕니다",
                    "이거 진짜 엄청 큽니다 이것도 간이 예술입니다 그리고 수육 이거 진짜 미쳤습니다"])
    m = align_words(lines, words)
    assert all(x is not None for x in m)
    starts = [x[0] for x in m]
    assert starts == sorted(starts)
    spoken = lambda k: "".join(w for s, e, w in words if s >= m[k][0] and e <= m[k][1])
    assert "반찬부터" in spoken(1) and "닭조림" not in spoken(1)
    assert "엄청" not in spoken(3) and "예술" in spoken(3)
    assert "미쳤습니다" in spoken(4)


def test_align_words_takes_last_retake():
    from matjip.voice import align_words
    lines = ["오늘은 여주 유가장에 왔어요.", "저희 부부 짬뽕 일등 집이에요."]
    words = _words(["오늘은 여주 유가장에 왔어", 1.0, "아 다시", 1.0, "오늘은 여주 유가장에 왔어요", 0.8,
                    "저희 부부 짬뽕 일등 집이에요"])
    m = align_words(lines, words)
    first_take_end = words[3][1]
    assert m[0][0] > first_take_end


def test_align_words_split_uses_breath_gap():
    from matjip.voice import align_words
    lines = ["맵기 단계가 여섯 개나 돼요.", "아내는 2단계, 저는 1단계예요."]
    words = [(16.57, 17.4, "맵기"), (17.47, 18.0, " 단계가"), (18.01, 19.89, " 6개나"), (19.89, 19.89, " 돼요"),
             (20.35, 21.05, " 안에는"), (21.05, 21.9, " 2단계,"), (21.93, 22.2, " 저는"), (22.25, 23.65, " 1단계에요")]
    m = align_words(lines, words)
    assert m[0][:2] == (16.57, 19.89)
    assert m[1][:2] == (20.35, 23.65)


def test_align_words_misheard_first_word_moves_to_next_line():
    from matjip.voice import align_words
    lines = ["예약하면서 먹고 싶은 음식을 말씀드리면 그걸 해 주시기도 해요.",
             "전용 주차장은 없어서 골목에 대셔야 하고요, 저녁엔 거의 늘 웨이팅이라 예약하고 가시는 게 편해요."]
    words = _words(["예약하면서 먹고 싶은 음식을 말씀드리면 그걸 해 주시기도 해요", 0.3,
                    "저녁 주차장은 없어서 골목에 대셔야 되구요 저녁엔 거의 늘 웨이팅이라 예약하고 가시는 게 좋습니다"])
    m = align_words(lines, words)
    second_start = [w for w in words if w[2] == " 저녁"][0][0]
    assert m[1][0] == second_start
