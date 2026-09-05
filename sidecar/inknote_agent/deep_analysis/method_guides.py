from inknote_agent.deep_analysis.models import AnalysisStrategy, MethodGuide


SYSTEMS_THINKING = MethodGuide(
    id="systems_thinking",
    name="系统思考",
    description="分析系统边界、要素、因果结构、反馈、延迟和潜在副作用。",
    applicable_when=[
        "存在多个相互影响因素",
        "局部优化可能产生长期副作用",
        "需要解释动态变化而非单一直接原因",
    ],
    avoid_when=[
        "简单事实查询",
        "单一且已经验证的直接因果问题",
        "明确的文件读取、格式转换或工具执行",
    ],
    principles=[
        "先明确系统边界",
        "区分证据、推断、假设和未知项",
        "不把相关性直接视为因果",
        "同时观察短期与长期影响",
        "没有闭合路径时不要声称存在反馈回路",
    ],
    analytical_moves=[
        "identify_system_boundary",
        "identify_variables",
        "build_causal_hypotheses",
        "compare_competing_explanations",
        "inspect_feedback_and_delays",
        "test_leverage_point_hypotheses",
    ],
    planning_phases=[
        {
            "id": "frame_system",
            "name": "界定系统与证据基础",
            "purpose": "明确系统边界、时间范围、关键变量，并区分事实、假设和未知项。",
            "analytical_moves": ["identify_system_boundary", "identify_variables"],
            "required_coverage": ["system_boundary", "key_factors", "assumptions"],
            "semantic_hooks": ["frame_review"],
        },
        {
            "id": "model_dynamics",
            "name": "构建因果与动态模型",
            "purpose": "形成竞争性因果假设，检查反馈路径、线性关系和时间延迟。",
            "analytical_moves": ["build_causal_hypotheses", "inspect_feedback_and_delays"],
            "required_coverage": ["causal_hypotheses", "feedback_or_linear_dynamics"],
            "semantic_hooks": ["dynamics_review"],
        },
        {
            "id": "validate_model",
            "name": "验证与证伪模型",
            "purpose": "比较竞争性解释，识别可区分它们的证据、反事实和验证方法。",
            "analytical_moves": ["compare_competing_explanations"],
            "required_coverage": [],
            "semantic_hooks": ["risk_review"],
        },
        {
            "id": "design_interventions",
            "name": "设计杠杆点与干预",
            "purpose": "提出可验证的杠杆点和最小干预，并评估短长期副作用。",
            "analytical_moves": ["test_leverage_point_hypotheses"],
            "required_coverage": ["possible_side_effects"],
            "semantic_hooks": ["option_review", "risk_review"],
        },
    ],
    required_coverage=[
        "system_boundary",
        "key_factors",
        "causal_hypotheses",
        "assumptions",
        "feedback_or_linear_dynamics",
        "possible_side_effects",
    ],
    allowed_strategies={
        AnalysisStrategy.SEQUENTIAL,
        AnalysisStrategy.EVIDENCE,
    },
    artifact_type="SystemsThinkingArtifact",
    evidence_validation_phase_id="validate_model",
)


FIRST_PRINCIPLES = MethodGuide(
    id="first_principles",
    name="第一性原理",
    description="将问题拆回约束、待验证假设和基础事实，再从可靠基础重建可检验结论。",
    applicable_when=[
        "现有做法或类比可能掩盖关键假设",
        "需要从约束和基础事实重新构造方案",
        "结论必须呈现清晰的推导链和最小验证动作",
    ],
    avoid_when=[
        "只需解释多因素反馈和时间延迟的系统动态问题",
        "简单事实查询或明确工具执行",
        "基础事实不足且无法通过现有上下文或工具补充",
    ],
    principles=[
        "先区分问题定义、硬约束与惯性做法",
        "把未经验证的前提明确标成待检验假设",
        "基础事实必须有输入或工具证据支持，不能由推导伪装",
        "每个结论应能追溯到基础事实、约束或显式假设",
        "优先提出成本最低且最有区分力的验证动作",
    ],
    analytical_moves=[
        "define_problem_and_constraints",
        "decompose_assumptions",
        "establish_foundational_facts",
        "reconstruct_from_facts",
        "trace_derivations",
        "design_minimal_validation",
    ],
    planning_phases=[
        {
            "id": "frame_problem",
            "name": "界定问题与约束",
            "purpose": "明确要解决的问题、成功标准、硬约束和当前未知项。",
            "analytical_moves": ["define_problem_and_constraints"],
            "required_coverage": ["problem_definition", "constraints"],
            "semantic_hooks": ["frame_review"],
        },
        {
            "id": "decompose_assumptions",
            "name": "拆解假设与基础事实",
            "purpose": "识别继承性前提，区分待验证假设与可依赖的基础事实。",
            "analytical_moves": ["decompose_assumptions", "establish_foundational_facts"],
            "required_coverage": ["assumptions_to_test", "foundational_facts"],
            "semantic_hooks": ["assumption_review"],
        },
        {
            "id": "reconstruct_solution",
            "name": "从基础重构推导",
            "purpose": "从事实与约束推出候选结论或方案，并保留每一步推导链。",
            "analytical_moves": ["reconstruct_from_facts", "trace_derivations"],
            "required_coverage": ["derivation_steps", "reconstructed_options"],
            "semantic_hooks": ["option_review"],
        },
        {
            "id": "validate_derivation",
            "name": "最小验证与边界检查",
            "purpose": "识别会推翻结论的缺口，并设计最小、可区分的验证动作。",
            "analytical_moves": ["design_minimal_validation"],
            "required_coverage": ["minimal_validation_steps"],
            "semantic_hooks": ["option_review", "risk_review"],
        },
    ],
    required_coverage=[
        "problem_definition",
        "constraints",
        "assumptions_to_test",
        "foundational_facts",
        "derivation_steps",
        "reconstructed_options",
        "minimal_validation_steps",
    ],
    allowed_strategies={AnalysisStrategy.SEQUENTIAL, AnalysisStrategy.EVIDENCE},
    artifact_type="FirstPrinciplesArtifact",
    evidence_validation_phase_id="validate_derivation",
)


CRITICAL_THINKING = MethodGuide(
    id="critical_thinking",
    name="批判性思维",
    description="解构核心主张、评估证据质量、分析推理链与潜在谬误、考察替代解释与最强反驳，校准结论置信度。",
    applicable_when=[
        "存在争议性论断、说服性论证或潜在偏见的观点",
        "需要评估证据是否充分支撑既有结论",
        "结论涉及重大决策，需考察替代解释与最强反驳",
    ],
    avoid_when=[
        "只需解释多因素反馈和时间延迟的系统动态问题（优先系统思考）",
        "需从物理/逻辑约束从零重构方案的问题（优先第一性原理）",
        "简单事实查询或明确工具执行",
    ],
    principles=[
        "严格区分事实、推断、假设与价值判断",
        "证据不足不等于结论为假（避免诉诸无知谬误）",
        "对支持与反对的证据采用一致的标准进行评估",
        "先钢人化原论点与反方论点，再指出推理缺陷与缺口",
        "明确列出改变当前判断所需的证据与证伪条件",
    ],
    analytical_moves=[
        "deconstruct_claims",
        "map_evidence_and_sources",
        "analyze_reasoning_and_fallacies",
        "examine_alternative_explanations",
        "construct_steelman_counterarguments",
        "assess_confidence_and_falsification",
    ],
    planning_phases=[
        {
            "id": "deconstruct_claims",
            "name": "解构主张与定义",
            "purpose": "明确核心主张、论题范围、关键术语定义及论点依托的前提假设。",
            "analytical_moves": ["deconstruct_claims"],
            "required_coverage": ["core_claims"],
            "semantic_hooks": ["claim_review"],
        },
        {
            "id": "map_evidence_and_sources",
            "name": "评估证据与来源",
            "purpose": "梳理支持与削弱主张的证据，评估来源可靠性及证据与主张的对应强度。",
            "analytical_moves": ["map_evidence_and_sources"],
            "required_coverage": ["evidence_evaluations"],
            "semantic_hooks": ["claim_review"],
        },
        {
            "id": "analyze_reasoning_and_counterarguments",
            "name": "审查推理与反驳",
            "purpose": "审查推理逻辑跳跃、隐藏假设、替代解释及最强反对论点（钢人化反驳）。",
            "analytical_moves": [
                "analyze_reasoning_and_fallacies",
                "examine_alternative_explanations",
                "construct_steelman_counterarguments",
            ],
            "required_coverage": [
                "reasoning_gaps",
                "alternative_explanations",
                "strongest_counterarguments",
            ],
            "semantic_hooks": ["claim_review", "synthesis_review"],
        },
        {
            "id": "synthesize_confidence",
            "name": "综合置信与反证",
            "purpose": "区分确凿事实与合理推断，校准结论置信度，列出改变该判断所需的关键反证。",
            "analytical_moves": ["assess_confidence_and_falsification"],
            "required_coverage": ["confidence_assessment", "falsification_conditions"],
            "semantic_hooks": ["synthesis_review"],
        },
    ],
    required_coverage=[
        "core_claims",
        "evidence_evaluations",
        "reasoning_gaps",
        "alternative_explanations",
        "strongest_counterarguments",
        "confidence_assessment",
        "falsification_conditions",
    ],
    allowed_strategies={AnalysisStrategy.SEQUENTIAL, AnalysisStrategy.EVIDENCE},
    artifact_type="CriticalThinkingArtifact",
    evidence_validation_phase_id="map_evidence_and_sources",
)


METHOD_GUIDES = {
    SYSTEMS_THINKING.id: SYSTEMS_THINKING,
    FIRST_PRINCIPLES.id: FIRST_PRINCIPLES,
    CRITICAL_THINKING.id: CRITICAL_THINKING,
}
