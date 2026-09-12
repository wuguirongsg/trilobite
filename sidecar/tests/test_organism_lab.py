from __future__ import annotations

from tlb_agent.autonomy.organism.adapters.lab import LabEnvironment


def _by_kind(env: LabEnvironment) -> dict[str, str]:
    return {item["kind"]: oid for oid, item in env.ground_truth().items()}


def test_same_seed_reproduces_objects_and_sequence() -> None:
    first = LabEnvironment(seed=42)
    second = LabEnvironment(seed=42)

    ids_a = sorted(item["id"] for item in first.objects())
    ids_b = sorted(item["id"] for item in second.objects())
    assert ids_a == ids_b

    for object_id in ids_a:
        for value in (0.0, 0.25, 0.75, 1.0):
            assert first.probe(object_id, value).value == second.probe(
                object_id, value
            ).value


def test_different_seed_changes_identity() -> None:
    first = {item["id"] for item in LabEnvironment(seed=1).objects()}
    second = {item["id"] for item in LabEnvironment(seed=2).objects()}

    assert first != second


def test_labels_never_appear_in_public_schema() -> None:
    env = LabEnvironment(seed=3)
    descriptor = env.objects()[0]
    observation = env.probe(descriptor["id"], 0.5)

    assert set(descriptor) == {"id", "availability"}
    assert set(observation.as_dict()) == {
        "object_id",
        "probe_index",
        "value",
        "availability",
    }
    assert "kind" not in env.schema()["observation"]
    assert env.schema()["version"] == 1


def test_stable_object_is_deterministic_for_fixed_input() -> None:
    env = LabEnvironment(seed=5)
    stable_id = _by_kind(env)["stable"]

    values = {env.probe(stable_id, 0.5).value for _ in range(4)}

    assert len(values) == 1


def test_multi_step_object_depends_on_previous_value() -> None:
    env = LabEnvironment(seed=5)
    object_id = _by_kind(env)["multi_step"]

    first = env.probe(object_id, 0.5).value
    second = env.probe(object_id, 0.5).value

    assert first != second


def test_noise_object_is_reproducible_per_object_and_index() -> None:
    env = LabEnvironment(seed=9)
    object_id = _by_kind(env)["noise"]

    observed = [env.probe(object_id, 0.3).value for _ in range(5)]
    replay = LabEnvironment(seed=9)
    replay_id = _by_kind(replay)["noise"]
    repeated = [replay.probe(replay_id, 0.9).value for _ in range(5)]

    assert observed == repeated


def test_noise_is_independent_of_other_objects_progress() -> None:
    quiet = LabEnvironment(seed=11)
    quiet_id = _by_kind(quiet)["noise"]
    busy = LabEnvironment(seed=11)
    busy_id = _by_kind(busy)["noise"]
    other = next(
        item["id"] for item in busy.objects() if item["id"] != busy_id
    )
    for value in (0.1, 0.2, 0.3):
        busy.probe(other, value)

    assert quiet.probe(quiet_id, 0.5).value == busy.probe(busy_id, 0.5).value


def test_drift_changes_hidden_relation_only() -> None:
    env = LabEnvironment(seed=7)
    truth = env.ground_truth()
    object_id = next(oid for oid, meta in truth.items() if meta["kind"] == "drift")
    drift_index = truth[object_id]["drift_index"]

    values = [env.probe(object_id, 0.5).value for _ in range(drift_index + 2)]

    before = values[:drift_index]
    assert len(set(before)) == 1
    assert values[drift_index] != before[0]
    assert all("drift" not in item for item in env.objects())


def test_sample_advances_clock_reproducibly() -> None:
    env = LabEnvironment(seed=13)
    object_id = _by_kind(env)["stable"]

    first = env.probe(object_id, 0.5)
    sampled = env.sample(object_id)

    assert sampled.probe_index == first.probe_index + 1
    assert 0.0 <= sampled.value <= 1.0

    replay = LabEnvironment(seed=13)
    replay_id = _by_kind(replay)["stable"]
    replay.probe(replay_id, 0.5)

    assert replay.sample(replay_id) == sampled


def test_unknown_object_raises() -> None:
    env = LabEnvironment(seed=1)

    try:
        env.probe("does-not-exist", 0.5)
    except KeyError:
        return
    raise AssertionError("expected KeyError for unknown lab object")
