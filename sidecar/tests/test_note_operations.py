from inknote_agent.note_operations.runner import split_markdown


def test_split_markdown_reassembles_all_content_at_boundaries():
    body = "# One\n" + ("a" * 40) + "\n\n# Two\n" + ("b" * 40)
    chunks = split_markdown(body, limit=50)
    assert "".join(chunks) == body
    assert len(chunks) == 2


def test_split_markdown_never_cuts_a_fenced_code_block():
    code = "```python\n" + ("x = 1\n" * 30) + "```\n"
    body = "# Before\ntext\n\n" + code + "\n# After\ntext\n"
    chunks = split_markdown(body, limit=60)
    assert "".join(chunks) == body
    assert code in chunks
