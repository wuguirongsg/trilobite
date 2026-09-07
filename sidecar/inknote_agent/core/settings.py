from pydantic_settings import BaseSettings


class AgentSettings(BaseSettings):
    """从环境变量读取配置，由 Rust sidecar.rs 在 spawn 时注入。"""

    # 端口握手（必须由 Rust 注入）
    inknote_port: int = 8765
    # Rust host API 端口（Agent 落盘回调，必须由 Rust 注入）
    inknote_host_port: int = 0
    # Rust host API bearer token（必须由 Rust 注入；除 /health 外均需携带）
    inknote_host_token: str = ""

    # 当前激活的 LLM 配置（Rust 从 Keychain 读取后注入）
    inknote_llm_provider: str = "anthropic"
    inknote_llm_model: str = "claude-sonnet-4-6"
    inknote_llm_base_url: str = ""

    # 通用 API Key（Rust 从 Keychain 读取对应 provider 的 key 后注入）
    inknote_api_key: str = ""

    # 图片生成配置（Rust 从 config + Keychain 注入）
    inknote_image_provider: str = "gemini"
    inknote_image_model: str = "gemini-3.1-flash-image"
    inknote_image_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    inknote_image_api_key: str = ""
    inknote_image_size: str = "1K"
    inknote_image_quality: str = "auto"

    # 图片识别（Vision）配置：主模型不支持视觉时，用独立模型理解附件图片
    inknote_vision_enabled: bool = False
    inknote_vision_provider: str = "gemini"
    inknote_vision_model: str = "gemini-2.5-flash"
    inknote_vision_base_url: str = ""
    inknote_vision_api_key: str = ""

    # 当前 vault 工作区目录（Rust spawn 时注入）
    inknote_vault_path: str = ""
    # 全局数据根 ~/.trilobite（Rust spawn 时注入）
    inknote_app_data_dir: str = ""
    # 当前项目 id，对应 ~/.trilobite/projects/{id}/
    inknote_project_id: str = ""

    # 可选工具允许列表（逗号分隔）；高权限工具 shell/python_repl 不在默认列表中
    # 可选值: shell, python_repl, filesystem_read, filesystem_write, filesystem_list
    inknote_tool_allowlist: str = ""

    # 搜索引擎 API Key（Rust 从 Keychain 读取后注入；空 = 使用 DuckDuckGo 免费兜底）
    inknote_tavily_api_key: str = ""
    inknote_serper_api_key: str = ""
    inknote_google_api_key: str = ""
    inknote_google_cse_id: str = ""     # Google Custom Search Engine ID（非敏感）
    inknote_bing_api_key: str = ""
    inknote_github_token: str = ""      # GitHub Personal Access Token（提升 API 速率）
    inknote_nasa_api_key: str = ""      # NASA Open APIs key（空则自动用 DEMO_KEY 低频限额）
    inknote_openalex_api_key: str = ""  # OpenAlex API key（可选，提高速率限制）
    inknote_semantic_scholar_api_key: str = ""  # Semantic Scholar API key（x-api-key，提高速率限制）

    # 科学数据分析工具（pandas / numpy / matplotlib，默认关闭）
    inknote_science_enabled: bool = False

    # 推理求解器（z3-solver / ortools，默认关闭；按需在 Settings 中安装）
    inknote_solvers_enabled: bool = False

    # Agent 单轮最大工具调用次数（full 档默认 24；tiny/light 另有硬顶）
    inknote_max_tool_rounds: int = 24

    # 任务结束前复盘（原 reflection_before_save；不再表示写笔记前检查）
    inknote_reflection_before_save: bool = True

    # 图片搜索 API Key（Rust 从 Keychain 读取后注入）
    inknote_unsplash_api_key: str = ""  # Unsplash Access Key（免费 50次/小时）
    inknote_pexels_api_key: str = ""    # Pexels API Key（免费 200次/小时）
    inknote_pixabay_api_key: str = ""   # Pixabay API Key（免费 5000次/天）

    model_config = {"env_prefix": "", "case_sensitive": False}
