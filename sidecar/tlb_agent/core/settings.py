from pydantic_settings import BaseSettings


class AgentSettings(BaseSettings):
    """从环境变量读取配置，由 Rust sidecar.rs 在 spawn 时注入。"""

    # 端口握手（必须由 Rust 注入）
    tlb_port: int = 8765
    # Rust host API 端口（Agent 落盘回调，必须由 Rust 注入）
    tlb_host_port: int = 0
    # Rust host API bearer token（必须由 Rust 注入；除 /health 外均需携带）
    tlb_host_token: str = ""
    tlb_voice_config: str = "{}"
    tlb_voice_session_token: str = ""
    tlb_voice_doubao_api_key: str = ""
    tlb_voice_allowed: bool = True

    # 当前激活的 LLM 配置（Rust 从 Keychain 读取后注入）
    tlb_llm_provider: str = "anthropic"
    tlb_llm_model: str = "claude-sonnet-4-6"
    tlb_llm_base_url: str = ""

    # 全部 LLM Provider 的 Key（JSON map: provider -> key）。
    # 供对话级模型绑定跨 Provider 取 Key；由 Rust 复用既有 Keychain 读取后注入。
    tlb_llm_keys: str = ""

    # 通用 API Key（Rust 从 Keychain 读取对应 provider 的 key 后注入）
    tlb_api_key: str = ""

    # 图片生成配置（Rust 从 config + Keychain 注入）
    tlb_image_provider: str = "gemini"
    tlb_image_model: str = "gemini-3.1-flash-image"
    tlb_image_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    tlb_image_api_key: str = ""
    tlb_image_size: str = "1K"
    tlb_image_quality: str = "auto"

    # 图片识别（Vision）配置：主模型不支持视觉时，用独立模型理解附件图片
    tlb_vision_enabled: bool = False
    tlb_vision_provider: str = "gemini"
    tlb_vision_model: str = "gemini-2.5-flash"
    tlb_vision_base_url: str = ""
    tlb_vision_api_key: str = ""

    # 当前 vault 工作区目录（Rust spawn 时注入）
    tlb_vault_path: str = ""
    # 全局数据根 ~/.trilobite（Rust spawn 时注入）
    tlb_app_data_dir: str = ""
    # 当前项目 id，对应 ~/.trilobite/projects/{id}/
    tlb_project_id: str = ""

    # 自身运行身份（Rust spawn 时注入）：让 Agent 知道自己如何运行、源码在哪、当前代际。
    tlb_runtime_mode: str = ""      # source | bundled
    tlb_managed_source: bool = False
    tlb_source_root: str = ""       # 可迭代的自身源码根
    tlb_generation_id: str = ""     # 当前 active UI 代际（无则为空）

    # 可选工具允许列表（逗号分隔）；高权限工具 shell/python_repl 不在默认列表中
    # 可选值: shell, python_repl, filesystem_read, filesystem_write, filesystem_list
    tlb_tool_allowlist: str = ""

    # 搜索引擎 API Key（Rust 从 Keychain 读取后注入；空 = 使用 DuckDuckGo 免费兜底）
    tlb_tavily_api_key: str = ""
    tlb_serper_api_key: str = ""
    tlb_google_api_key: str = ""
    tlb_google_cse_id: str = ""     # Google Custom Search Engine ID（非敏感）
    tlb_bing_api_key: str = ""
    tlb_github_token: str = ""      # GitHub Personal Access Token（提升 API 速率）
    tlb_nasa_api_key: str = ""      # NASA Open APIs key（空则自动用 DEMO_KEY 低频限额）
    tlb_openalex_api_key: str = ""  # OpenAlex API key（可选，提高速率限制）
    tlb_semantic_scholar_api_key: str = ""  # Semantic Scholar API key（x-api-key，提高速率限制）

    # 科学数据分析工具（pandas / numpy / matplotlib，默认关闭）
    tlb_science_enabled: bool = False

    # 推理求解器（z3-solver / ortools，默认关闭；按需在 Settings 中安装）
    tlb_solvers_enabled: bool = False

    # Agent 单轮最大工具调用次数（full 档默认 100；tiny/light 另有硬顶）
    tlb_max_tool_rounds: int = 100

    # SNN 基座（状态→特征→发放→读出）的 worker 与 checkpoint 绝对路径。
    # 这两个字段只决定基座能否加载，不构成任何执行授权；自主工具执行已在
    # 2026-10-21 拆除，没有可以重新打开它的开关。
    tlb_snn_worker: str = ""
    tlb_snn_checkpoint: str = ""

    # 任务结束前复盘（原 reflection_before_save；不再表示写笔记前检查）
    tlb_reflection_before_save: bool = True

    # 图片搜索 API Key（Rust 从 Keychain 读取后注入）
    tlb_unsplash_api_key: str = ""  # Unsplash Access Key（免费 50次/小时）
    tlb_pexels_api_key: str = ""    # Pexels API Key（免费 200次/小时）
    tlb_pixabay_api_key: str = ""   # Pixabay API Key（免费 5000次/天）

    model_config = {"env_prefix": "", "case_sensitive": False}
