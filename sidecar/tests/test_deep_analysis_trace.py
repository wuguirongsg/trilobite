import json

from inknote_agent.deep_analysis.models import (
    AnalysisPlan,
    DeepAnalysisArtifact,
    DeepAnalysisExecutionResult,
    DeepAnalysisStageResult,
)
from inknote_agent.deep_analysis.trace import DeepAnalysisTraceRecorder


def test_trace_records_structured_metadata_without_prompts(tmp_path, capsys) -> None:
    plan = AnalysisPlan.model_validate(
        {
            "primary_method": "systems_thinking",
            "selection_reason": "存在多因素反馈",
            "stages": [
                {
                    "id": "scope",
                    "title": "界定边界",
                    "objective": "明确范围",
                    "method_phases": ["frame_system"],
                    "questions": ["边界是什么？"],
                    "strategy": "sequential_analysis",
                    "expected_output": "边界",
                    "exit_condition": "questions_answered",
                },
                {
                    "id": "dynamics",
                    "title": "分析动态",
                    "objective": "形成因果假设",
                    "method_phases": [
                        "model_dynamics",
                        "validate_model",
                        "design_interventions",
                    ],
                    "questions": ["如何相互影响？"],
                    "strategy": "sequential_analysis",
                    "depends_on": ["scope"],
                    "expected_output": "动态",
                    "exit_condition": "objective_satisfied",
                },
            ],
            "expected_artifact": "系统分析",
        }
    )
    artifact = DeepAnalysisArtifact.model_validate(
        {
            "run_id": "da-trace",
            "method": "systems_thinking",
            "problem": "问题",
            "conclusion": "结论",
            "key_findings": ["发现"],
            "evidence_refs": [],
            "assumptions": ["假设"],
            "unresolved_questions": [],
            "recommended_next_actions": ["验证"],
            "coverage": {"system_boundary": True},
            "method_output": {
                "system_boundary": "边界",
                "key_factors": ["因素"],
                "causal_hypotheses": ["因果"],
                "feedback_or_linear_dynamics": ["反馈"],
                "possible_side_effects": ["副作用"],
            },
        }
    )
    result = DeepAnalysisExecutionResult(
        run_id="da-trace",
        plan=plan,
        stages=[
            DeepAnalysisStageResult(
                stage_id="scope", summary="阶段摘要", assumptions=["假设"]
            )
        ],
        evidence=[],
        artifact=artifact,
        model_calls=4,
        tool_calls=0,
        evidence_rounds=0,
        elapsed_seconds=1.5,
    )

    recorder = DeepAnalysisTraceRecorder(
        str(tmp_path),
        parent_run_id="parent-1",
        conversation_id="conv-1",
        provider="deepseek",
        model="deepseek-v4-flash",
    )
    recorder.event(
        "da-trace",
        "llm.attempt.error",
        operation="stage",
        stage_id="scope",
        mode="function_calling",
        error_type="InvalidRequestError",
        error_summary="api_key=secret-value response_format unsupported",
    )
    path = recorder.success(result)
    payload = json.loads(path.read_text(encoding="utf-8"))
    terminal = capsys.readouterr().err

    assert payload["parent_run_id"] == "parent-1"
    assert payload["conversation_id"] == "conv-1"
    assert payload["method"] == "systems_thinking"
    assert payload["usage"]["model_calls"] == 4
    assert payload["events"][0]["event"] == "llm.attempt.error"
    assert payload["events"][0]["provider"] == "deepseek"
    assert payload["events"][-1]["event"] == "run.done"
    assert "[deep-analysis]" in terminal
    assert '"mode": "function_calling"' in terminal
    assert "secret-value" not in terminal
    serialized = json.dumps(payload, ensure_ascii=False)
    assert "secret-value" not in serialized
    assert "prompt" not in serialized.lower()
    assert "messages" not in serialized.lower()

def test_trace_records_supporting_lenses_and_lens_outputs(tmp_path) -> None:
    plan = AnalysisPlan.model_validate(
        {
            "primary_method": "critical_thinking",
            "selection_reason": "审核论据",
            "supporting_lenses": ["steelman", "premortem"],
            "stages": [
                {
                    "id": "audit",
                    "title": "论证审查",
                    "objective": "解构主张与综合置信",
                    "method_phases": ["deconstruct_claims", "synthesize_confidence"],
                    "questions": ["论据真实性？"],
                    "strategy": "sequential_analysis",
                    "lens_requirements": [
                        {
                            "lens_id": "steelman",
                            "hook": "claim_review",
                            "instructions": "强行给出最强合理解释",
                        },
                        {
                            "lens_id": "premortem",
                            "hook": "risk_review",
                            "instructions": "强行进行失败预演",
                        },
                    ],
                    "expected_output": "审查产物",
                    "exit_condition": "objective_satisfied",
                }
            ],
            "expected_artifact": "审查产物",
        }
    )
    from inknote_agent.deep_analysis.models import CriticalThinkingArtifact
    artifact = CriticalThinkingArtifact.model_validate(
        {
            "run_id": "da-trace-lens",
            "method": "critical_thinking",
            "problem": "论点分析",
            "conclusion": "分析结论",
            "key_findings": ["发现1"],
            "evidence_refs": [],
            "facts": ["事实1"],
            "assumptions": ["假设1"],
            "unresolved_questions": [],
            "recommended_next_actions": ["行动1"],
            "coverage": {
                "core_claims": True,
                "evidence_evaluations": True,
                "reasoning_gaps": True,
                "alternative_explanations": True,
                "strongest_counterarguments": True,
                "confidence_assessment": True,
                "falsification_conditions": True,
            },
            "method_output": {
                "core_claims": ["核心主张"],
                "evidence_evaluations": ["证据有效"],
                "reasoning_gaps": ["推理断环"],
                "alternative_explanations": ["替代解释"],
                "strongest_counterarguments": ["最强反驳"],
                "confidence_assessment": "高置信",
                "falsification_conditions": ["反证条件"],
            },
            "lens_outputs": {
                "steelman": {
                    "strongest_interpretation": "局部优化解释",
                    "key_counterexamples": ["反例1"],
                    "conclusion_adjustment_space": "调整空间",
                },
                "premortem": {
                    "failure_scenarios": ["灾难情景"],
                    "hidden_triggers": ["隐蔽诱因"],
                    "preventive_safeguards": ["熔断动作"],
                },
            },
        }
    )
    result = DeepAnalysisExecutionResult(
        run_id="da-trace-lens",
        plan=plan,
        stages=[
            DeepAnalysisStageResult(
                stage_id="audit",
                summary="审查已完成",
                evidence_refs=[],
                assumptions=[],
                unknowns=[],
                output={},
            )
        ],
        evidence=[],
        artifact=artifact,
        model_calls=2,
        tool_calls=1,
        evidence_rounds=0,
        elapsed_seconds=2.0,
    )
    recorder = DeepAnalysisTraceRecorder(str(tmp_path), parent_run_id="p-1", conversation_id="c-1")
    path = recorder.success(result)
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert payload["supporting_lenses"] == ["steelman", "premortem"]
    assert payload["supporting_lens_display_names"] == ["钢人化", "失败预演"]
    assert len(payload["plan"][0]["lens_requirements"]) == 2
    assert payload["plan"][0]["lens_requirements"][0]["lens_id"] == "steelman"
    assert "steelman" in payload["lens_outputs"]
    assert "premortem" in payload["lens_outputs"]
    assert payload["lens_outputs"]["steelman"]["strongest_interpretation"] == "局部优化解释"
