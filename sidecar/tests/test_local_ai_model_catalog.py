import json
from pathlib import Path


CATALOG = (
    Path(__file__).resolve().parents[2]
    / "scripts"
    / "local-ai-model-catalog.json"
)


def test_packaged_local_model_catalog_has_five_qwen_tiers():
    models = json.loads(CATALOG.read_text(encoding="utf-8"))

    assert [model["parameter_count_billions"] for model in models] == [
        4,
        8,
        14,
        27,
        30,
    ]
    assert all(model["id"].startswith("qwen") for model in models)
    assert all("/qwen" in model["repo"].lower() for model in models)
    assert len({model["id"] for model in models}) == len(models) == 5
    assert all(len(model["sha256"]) == 64 for model in models)
