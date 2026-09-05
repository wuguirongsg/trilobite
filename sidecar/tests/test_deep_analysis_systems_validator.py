import pytest

from inknote_agent.deep_analysis.method_guides import SYSTEMS_THINKING
from inknote_agent.deep_analysis.models import DeepAnalysisArtifact
from inknote_agent.deep_analysis.validators import ArtifactValidationError, validate_systems_artifact


def _artifact() -> DeepAnalysisArtifact:
    return DeepAnalysisArtifact.model_validate(
        {
            "run_id": "da-1",
            "method": "systems_thinking",
            "problem": "留存下降",
            "conclusion": "存在供给与互动的强化关系",
            "key_findings": ["供给下降先于互动下降"],
            "evidence_refs": [],
            "assumptions": ["时间顺序代表可能因果方向"],
            "unresolved_questions": [],
            "recommended_next_actions": ["验证分群数据"],
            "coverage": {field: True for field in SYSTEMS_THINKING.required_coverage},
            "method_output": {
                "system_boundary": "最近一个月的活跃用户",
                "key_factors": ["内容供给", "互动"],
                "causal_hypotheses": ["供给下降导致互动下降"],
                "feedback_or_linear_dynamics": ["互动下降削弱供给激励"],
                "possible_side_effects": ["短期刺激损害长期内容质量"],
            },
        }
    )


def test_systems_artifact_required_coverage_is_deterministic() -> None:
    artifact = _artifact()
    assert validate_systems_artifact(artifact, SYSTEMS_THINKING, []) is artifact


def test_systems_artifact_cannot_claim_empty_coverage() -> None:
    artifact = _artifact()
    artifact.method_output.causal_hypotheses = []
    with pytest.raises(ArtifactValidationError, match="causal_hypotheses"):
        validate_systems_artifact(artifact, SYSTEMS_THINKING, [])


def test_systems_artifact_cannot_invent_evidence_id() -> None:
    artifact = _artifact()
    artifact.evidence_refs = ["ev-missing"]
    with pytest.raises(ArtifactValidationError, match="不存在的证据"):
        validate_systems_artifact(artifact, SYSTEMS_THINKING, [])
