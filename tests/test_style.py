from matjip import style


def test_diffs_only_changed_lines():
    v = {"lines": [
        {"n": 1, "found": True, "text": "반찬부터 간이 정말 완벽해요.", "spoken": "반찬부터 간이 정말 완벽해요"},
        {"n": 2, "found": True, "text": "이것도 간이 딱 맞아요.", "spoken": "이것도 간이 딱 맞더라고요"},
        {"n": 3, "found": False, "text": "없는 문장"},
    ]}
    assert style.diffs(v) == [{"script": "이것도 간이 딱 맞아요.", "spoken": "이것도 간이 딱 맞더라고요"}]


def test_prompt_block_uses_saved_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("MATJIP_WORK_DIR", str(tmp_path))
    assert style.prompt_block() == ""
    (tmp_path / "_말투").mkdir()
    (tmp_path / "_말투" / "style.json").write_text(
        '{"rules": ["~해요 대신 ~하더라고요"], "examples": [{"script": "a", "spoken": "b", "from": "x"}]}',
        encoding="utf-8")
    block = style.prompt_block()
    assert "~하더라고요" in block and "대본: a → 실제: b" in block
