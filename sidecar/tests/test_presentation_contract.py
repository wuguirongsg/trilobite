import pytest

from tlb_agent.presentations.schema import Draft, Manifest, check_schema, relative_path


def test_package_contract_is_library_independent_and_rejects_paths():
    source = Draft(title="experiment", manifest=Manifest(), files={"index.html": "<h1>test</h1>"})
    assert source.manifest.dependencies == []
    for path in ("../secret", "/secret", "x/../y", "C:/data", "a\\b", "__presentation/runtime.js"):
        with pytest.raises(ValueError):
            relative_path(path)
    with pytest.raises(ValueError):
        Draft(title="test", manifest=Manifest(), files={"index.html": "x", "deps/library.js": "x"})


def test_bounded_state_and_actions_reject_refs_and_invalid_values():
    schema = {"type": "object", "properties": {"a": {"type": "number", "minimum": -3, "maximum": 3}}, "required": ["a"]}
    check_schema(schema, {"a": 2})
    for value in ({"a": float("nan")}, {"a": 4}, {"a": "2"}, {"a": True}, {"a": 1, "extra": 3}):
        with pytest.raises(ValueError):
            check_schema(schema, value)
    with pytest.raises(ValueError):
        check_schema({"type": "object", "$ref": "https://other.test"}, {})
