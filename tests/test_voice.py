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
