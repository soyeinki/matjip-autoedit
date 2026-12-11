from matjip.script import build_prompt, estimate_seconds, to_markdown

SCENES = {
    "summary": {"flow": "상차림 후 짬뽕", "top_moments": [{"clip": "02", "start": 1, "end": 3, "reason": "면"}],
                "duplicates": [{"clips": ["04", "05"], "keep": "05", "note": "같은 구도"}]},
    "clips": [{"id": "02", "segments": [
        {"start": 0, "end": 4, "scene_type": "먹는 장면", "highlight": 5, "description": "면 들기", "usable": True},
        {"start": 4, "end": 6, "scene_type": "기타", "highlight": 1, "description": "흔들림", "usable": False}]}],
}


def test_prompt_includes_memo_and_only_usable():
    p = build_prompt(SCENES, "여주 짬뽕")
    assert "여주 짬뽕" in p and "면 들기" in p and "흔들림" not in p and "04, 05 → 05" in p


def test_estimate_seconds():
    assert estimate_seconds("짬뽕 맛집이에요") == round(7 / 6, 1)


def test_markdown():
    line = {"text": "안녕하세요", "clip": "02", "start": 0, "end": 2, "caption": "유가장"}
    md = to_markdown("t", {"longform": [line], "shorts": [], "missing": ["가격"]})
    assert "1. 안녕하세요" in md and "자막: 유가장" in md and "- 가격" in md
