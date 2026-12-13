import { invoke } from "@tauri-apps/api/core";
import type {
  AppConfig,
  ColumnDef,
  DatabaseMeta,
  GitCommit,
  GitFileDiff,
  GitStatus,
  ImportResult,
  NoteAsset,
  PaginatedRows,
  PaginationParams,
  QueryResult,
  SearchHit,
  SyncResult,
  TableMeta,
  VaultResource,
  WorkspaceEntry,
  ModifyColumnDef,
  ProjectSummary,
  ProjectDetail,
  CreateProjectInput,
  RequirementItem,
  CreateRequirementInput,
  UpdateRequirementInput,
  DeliverableNode,
  MaterialItem,
  ContextItem,
  ContextTypeDef,
  ProjectTask,
  TaskLink,
  ChecklistItem,
  Milestone,
  Whiteboard,
  CreateWhiteboardInput,
  UpdateWhiteboardInput,
  DevLogEntry,
} from "../types";

export interface StatusTelemetry {
  latency_ms: number | null;
  sidecar_cpu_pct: number | null;
  memory_mb: number | null;
  error_count: number;
  encoding: string;
}

export interface ActiveLlm {
  provider: string;
  model: string;
  base_url?: string;
  reasoning_effort: ReasoningEffort;
  max_output_tokens?: number;
  temperature?: number;
  context_window_tokens?: number;
}

export interface LlmProfile {
  model: string;
  base_url?: string;
  reasoning_effort: ReasoningEffort;
  max_output_tokens?: number;
  temperature?: number;
  context_window_tokens?: number;
  /** 该模型的协议覆盖：auto / anthropic / openai。缺省跟随所属自定义平台。 */
  protocol?: LlmProtocol;
}

/** 自定义平台的协议：auto = 按模型族推断（Claude → Messages，其余 → Chat）。 */
export type LlmProtocol = "auto" | "anthropic" | "openai";

/** 用户在设置里自行添加的第三方 LLM 平台（每个平台独立存 Base URL 与 API Key）。 */
export interface CustomProvider {
  id: string;
  label: string;
  base_url?: string;
  protocol: LlmProtocol;
}

export type ReasoningEffort =
  | "provider_default"
  | "none"
  | "auto"
  | "minimal"
  | "low"
  | "medium"
  | "high"
  | "xhigh"
  | "max";

export interface LlmGenerationOptions {
  reasoningEffort?: ReasoningEffort;
  maxOutputTokens?: number;
  temperature?: number;
  contextWindowTokens?: number;
  /** 仅自定义平台使用；内置 Provider 会被后端忽略。 */
  protocol?: LlmProtocol;
}

/** 对话级模型绑定：该对话后续回合使用的模型内联快照（REQ-29）。 */
export interface ConversationLlmOverride {
  provider: string;
  model: string;
  baseUrl?: string;
  reasoningEffort?: ReasoningEffort;
  maxOutputTokens?: number;
  temperature?: number;
  contextWindowTokens?: number;
  updatedAt: number;
}

/**
 * 执行审批档位。
 *
 * - `user`：每次需要授权时问用户
 * - `auto_review`：由独立审查智能体逐项判定，无法确认即拒绝（新会话默认）
 * - `full`：跳过审批直接执行，**不是沙箱**
 */
export type ApprovalMode = "user" | "auto_review" | "full";

/** 档位归属：本对话自己的设置，还是新会话默认。 */
export type ApprovalScope = "conversation" | "default";

export interface ConvApprovalState {
  mode: ApprovalMode;
  scope: ApprovalScope;
}

/** 单个 Provider 的模型目录项（供对话级模型下拉渲染）。 */
export interface LlmCatalogEntry {
  provider: string;
  /** 该 Provider 下已保存的按模型配置（模型 ID → profile）。 */
  profiles: Record<string, LlmProfile>;
  models: string[];
  apiKeyConfigured: boolean;
  isLocal: boolean;
}

export interface ImageGenerationConfig {
  provider: string;
  model: string;
  base_url?: string;
  size: string;
  quality: string;
}

export interface VisionConfig {
  enabled: boolean;
  provider: string;
  model: string;
  base_url?: string;
}

/** 判断模型（TypeSafe Jev / System One）非敏感配置；API Key 只存系统安全存储。 */
export interface JudgmentConfig {
  enabled: boolean;
  provider: string;
  model: string;
  base_url: string;
}

export interface SearchConfig {
  engine: string;
  google_cse_id: string;
}

export interface RuntimeArtifactStatus {
  id: string;
  kind: "sidecar" | "llama_cpp" | "model" | "chromium" | "node" | "ui_toolchain";
  version: string;
  target: string;
  installed: boolean;
  verification_pending: boolean;
  path?: string;
  /** 由已签名 catalog 声明的可选镜像；不能传入任意 URL。 */
  sources: ("tlb" | "hugging_face" | "model_scope" | "mirror")[];
  license_url: string;
  license_acceptance_required: boolean;
  /** 用户自添加的模型：可以删除，且不做 SHA-256 校验。 */
  user_defined: boolean;
  model?: {
    display_name: string;
    parameter_count_billions: number;
    min_free_memory_bytes: number;
    recommended_free_memory_bytes: number;
    max_context_tokens: number;
    default_context_tokens: number;
    capability: "light" | "agent_basic" | "agent_full";
  };
  recommendation?: {
    level: "recommended" | "minimum_only" | "not_recommended" | "unknown";
    reasons: string[];
  };
}

export interface LocalAiStatus {
  state: "stopped" | "starting" | "ready" | "failed" | "crashed";
  model_id?: string;
  alias?: string;
  base_url?: string;
  error?: string;
  recent_logs: string[];
}

export const api = {
  saveAsset: (
    bytes: number[],
    mimeType: string,
    originalName?: string,
    noteId?: string,
    draftFolder?: string,
  ) =>
    invoke<NoteAsset>("save_asset", {
      bytes,
      mimeType,
      originalName,
      noteId,
      draftFolder,
    }),

  savePasteImage: (bytes: number[], extension: string) =>
    invoke<string>("save_paste_image", { bytes, extension }),

  readImageDataUrl: (path: string) =>
    invoke<string>("read_image_data_url", { path }),

  previewDocument: (path: string) =>
    invoke<{
      kind: "pdf" | "word" | "text";
      title: string;
      markdown: string;
      plain_text: string;
    }>("preview_document", { filePath: path }),

  resolveAssetPath: (
    relativePath: string,
    noteId?: string,
    draftFolder?: string,
    projectId?: string | null,
  ) =>
    invoke<string>("resolve_asset_path", {
      relativePath,
      noteId,
      draftFolder,
      projectId: projectId ?? null,
    }),

  resolveAssetPaths: (
    requests: {
      relative_path: string;
      note_id?: string;
      draft_folder?: string;
      project_id?: string | null;
    }[],
  ) =>
    invoke<{ resolved_path: string | null; error: string | null }[]>("resolve_asset_paths", {
      requests,
    }),

  // scope 省略 / "active" = 只列当前活跃项目；"all" = 汇总数据根下所有项目（Gallery 用）。
  listVaultResources: (scope?: "active" | "all") =>
    invoke<VaultResource[]>("list_vault_resources", { scope: scope ?? null }),

  // REQ-63：面板的根 = 「当前选中对话的绑定项目」；projectId 为空时 Rust 回落到
  // 默认工作区（兼容未绑定对话与旧调用点）。
  listWorkspaceDir: (path?: string, projectId?: string | null) =>
    invoke<WorkspaceEntry[]>("list_workspace_dir", {
      path: path ?? null,
      projectId: projectId ?? null,
    }),
  readWorkspaceFile: (path: string, projectId?: string | null) =>
    invoke<string>("read_workspace_file", { path, projectId: projectId ?? null }),
  // REQ-83：内嵌文档预览读取文件原始字节（base64），路径经与 readWorkspaceFile 相同的校验。
  readWorkspaceFileBytes: (path: string, projectId?: string | null) =>
    invoke<string>("read_workspace_file_bytes", { path, projectId: projectId ?? null }),
  writeWorkspaceFile: (path: string, content: string, projectId?: string | null) =>
    invoke<void>("write_workspace_file", { path, content, projectId: projectId ?? null }),
  createWorkspaceFile: (path: string, content: string, projectId?: string | null) =>
    invoke<void>("create_workspace_file", { path, content, projectId: projectId ?? null }),
  // REQ-131：新建目录 / 把系统剪贴板里的文件粘贴进工作区目录。
  createWorkspaceDir: (path: string, projectId?: string | null) =>
    invoke<string>("create_workspace_dir", { path, projectId: projectId ?? null }),
  pasteWorkspaceEntriesFromClipboard: (targetDir?: string, projectId?: string | null) =>
    invoke<string[]>("paste_workspace_entries_from_clipboard", {
      targetDir: targetDir ?? null,
      projectId: projectId ?? null,
    }),
  resolveWorkspacePath: (path: string, projectId?: string | null) =>
    invoke<string>("resolve_workspace_path", { path, projectId: projectId ?? null }),
  // 附件校验用：只取绝对路径/名称/大小，不读内容（读内容会把添加附件变成全文传输）。
  workspaceFileMeta: (path: string, projectId?: string | null) =>
    invoke<{ absolute_path: string; name: string; size: number }>("workspace_file_meta", {
      path,
      projectId: projectId ?? null,
    }),
  // REQ-96：文件树右键菜单的条目操作（重命名 / 删除 / 复制 / 移动 / 定位 / 绝对路径）。
  renameWorkspaceEntry: (path: string, newName: string, projectId?: string | null) =>
    invoke<string>("rename_workspace_entry", { path, newName, projectId: projectId ?? null }),
  deleteWorkspaceEntry: (path: string, projectId?: string | null) =>
    invoke<void>("delete_workspace_entry", { path, projectId: projectId ?? null }),
  copyWorkspaceEntry: (path: string, targetDir: string, projectId?: string | null) =>
    invoke<string>("copy_workspace_entry", { path, targetDir, projectId: projectId ?? null }),
  moveWorkspaceEntry: (path: string, targetDir: string, projectId?: string | null) =>
    invoke<string>("move_workspace_entry", { path, targetDir, projectId: projectId ?? null }),
  revealWorkspaceEntry: (path: string, projectId?: string | null) =>
    invoke<void>("reveal_workspace_entry", { path, projectId: projectId ?? null }),
  resolveWorkspaceEntryPath: (path: string, projectId?: string | null) =>
    invoke<string>("resolve_workspace_entry_path", { path, projectId: projectId ?? null }),
  ackAppAction: (input: {
    actionId: string;
    status: string;
    code: string;
    summary: string;
    result?: Record<string, unknown>;
  }) => invoke<unknown>("ack_app_action", { input }),
  listPendingAppActions: () => invoke<unknown[]>("list_pending_app_actions"),
  registerAppUiCapabilities: (capabilities: {
    supportedSchemaVersions: number[];
    supportedActions: string[];
    uiInstanceId?: string | null;
  }) => invoke<unknown>("register_app_ui_capabilities", { capabilities }),
  reportAppUiState: (snapshot: {
    bridgeConnected: boolean;
    view: string | null;
    currentFile: string | null;
    pendingUnsavedDecision: boolean | null;
    settingsTab: string | null;
  }) => invoke<void>("report_app_ui_state", { snapshot }),

  openVaultResource: (
    relativePath: string,
    noteId?: string,
    draftFolder?: string,
    projectId?: string | null,
  ) =>
    invoke<void>("open_vault_resource", {
      relativePath,
      noteId,
      draftFolder,
      projectId: projectId ?? null,
    }),

  deleteVaultResource: (relativePath: string, projectId?: string | null) =>
    invoke<void>("delete_vault_resource", { relativePath, projectId: projectId ?? null }),

  gitStatus: (projectId?: string | null) =>
    invoke<GitStatus>("git_status", { projectId: projectId ?? null }),

  gitDiffFile: (path: string, projectId?: string | null) =>
    invoke<GitFileDiff>("git_diff_file", { path, projectId: projectId ?? null }),

  gitPush: () => invoke<void>("git_push"),

  gitPushTo: (remote: string, branch: string) =>
    invoke<{ ok: boolean; message: string }>("git_push_to", { remote, branch }),

  gitSetRemote: (name: string, url: string, projectId?: string | null) =>
    invoke<void>("git_set_remote", { name, url, projectId }),

  gitListRemotes: (projectId?: string | null) =>
    invoke<Array<{ name: string; url: string }>>("git_list_remotes", { projectId }),

  gitGetSyncConfig: (projectId: string) =>
    invoke<{ remote: string; branch: string }>("git_get_sync_config", { projectId }),

  gitSetSyncConfig: (projectId: string, remote: string, branch: string) =>
    invoke<void>("git_set_sync_config", { projectId, remote, branch }),

  gitHasRemote: (projectId?: string | null) =>
    invoke<boolean>("git_has_remote", { projectId: projectId ?? null }),

  gitCommitAll: (message?: string, projectId?: string | null) =>
    invoke<GitStatus>("git_commit_all", { message, projectId: projectId ?? null }),

  gitSync: (projectId?: string | null) => invoke<SyncResult>("git_sync", { projectId }),
  gitForcePush: () => invoke<void>("git_force_push"),

  gitLog: (limit?: number, offset?: number, projectId?: string | null) =>
    invoke<GitCommit[]>("git_log", { limit, offset, projectId: projectId ?? null }),

  gitSetCred: (kind: string, value?: string, projectId?: string | null) =>
    invoke<void>("git_set_cred", { kind, value, projectId }),

  gitGetCredKind: (projectId?: string | null) => invoke<string>("git_get_cred_kind", { projectId }),

  setGitConfig: (params: {
    remote?: string;
    branch?: string;
    sshKeyPath?: string | null;
  }) =>
    invoke<void>("set_git_config", {
      remote: params.remote,
      branch: params.branch,
      sshKeyPath: params.sshKeyPath,
    }),

  hasApiKey: (provider: string) =>
    invoke<boolean>("has_api_key", { provider }),

  setApiKey: (provider: string, key: string) =>
    invoke<void>("set_api_key", { provider, key }),

  deleteApiKey: (provider: string) =>
    invoke<void>("delete_api_key", { provider }),

  getConfig: () => invoke<AppConfig>("get_config"),

  setActiveLlm: (
    provider: string,
    model: string,
    baseUrl?: string,
    options: LlmGenerationOptions = {},
  ) => invoke<void>("set_active_llm", { provider, model, baseUrl, ...options }),

  getActiveLlm: () =>
    invoke<ActiveLlm>("get_active_llm"),

  getLlmProfiles: () =>
    invoke<Record<string, Record<string, LlmProfile>>>("get_llm_profiles"),

  /** 全部已配置 Provider 的模型目录（profile + 历史模型 + 是否配 key）。 */
  getLlmCatalog: () =>
    invoke<LlmCatalogEntry[]>("get_llm_catalog"),

  /** 设置/清除某对话的模型绑定；传 null 清除，回落全局默认。 */
  setConvLlm: (id: string, llmOverride: ConversationLlmOverride | null, owner?: "main_agent" | "companion") =>
    invoke<unknown>("set_conv_llm", { id, llmOverride, owner }),

  /** 设置某对话的执行审批档位（会话级，下一轮生效）。 */
  setConvApprovalMode: (id: string, mode: ApprovalMode, owner?: "main_agent" | "companion") =>
    invoke<ApprovalMode>("set_conv_approval_mode", { id, mode, owner }),

  /** 读取某对话当前的执行审批档位；缺省 user。 */
  getConvApprovalState: (id: string, owner?: "main_agent" | "companion") =>
    invoke<ConvApprovalState>("get_conv_approval_state", { id, owner }),

  /** 读取「新会话默认」审批档位（新对话与伙伴自驱会话都继承它）。 */
  getDefaultApprovalMode: () => invoke<ApprovalMode>("get_default_approval_mode"),

  /** 设置「新会话默认」审批档位。 */
  setDefaultApprovalMode: (mode: ApprovalMode) =>
    invoke<ApprovalMode>("set_default_approval_mode", { mode }),

  saveLlmProfile: (
    provider: string,
    model: string,
    baseUrl?: string,
    options: LlmGenerationOptions = {},
  ) => invoke<void>("save_llm_profile", { provider, model, baseUrl, ...options }),

  getLlmModelHistory: () =>
    invoke<Record<string, string[]>>("get_llm_model_history"),

  getCustomProviders: () => invoke<CustomProvider[]>("get_custom_providers"),

  /** 新增（不带 id）或编辑（带 id）一个自定义平台，返回更新后的完整列表。 */
  upsertCustomProvider: (input: {
    id?: string;
    label: string;
    baseUrl?: string;
    protocol?: LlmProtocol;
  }) => invoke<CustomProvider[]>("upsert_custom_provider", input),

  /** 删除平台，连带清除其 Keychain 凭据、模型 profile 与历史。 */
  deleteCustomProvider: (id: string) =>
    invoke<CustomProvider[]>("delete_custom_provider", { id }),

  forgetLlmModel: (provider: string, model: string) =>
    invoke<void>("forget_llm_model", { provider, model }),

  /** 删除某个已保存模型的配置；返回被删的是否正是当前生效模型。 */
  deleteLlmProfile: (provider: string, model: string) =>
    invoke<boolean>("delete_llm_profile", { provider, model }),

  getImageGenerationConfig: () =>
    invoke<ImageGenerationConfig>("get_image_generation_config"),

  setImageGenerationConfig: (
    provider: string,
    model: string,
    baseUrl: string | undefined,
    size: string,
    quality: string,
  ) =>
    invoke<void>("set_image_generation_config", {
      provider,
      model,
      baseUrl,
      size,
      quality,
    }),

  getVisionConfig: () => invoke<VisionConfig>("get_vision_config"),

  getJudgmentConfig: () => invoke<JudgmentConfig>("get_judgment_config"),

  setJudgmentConfig: (
    enabled: boolean,
    provider: string,
    model: string,
    baseUrl: string | undefined,
  ) =>
    invoke<void>("set_judgment_config", {
      enabled,
      provider,
      model,
      baseUrl,
    }),

  setVisionConfig: (
    enabled: boolean,
    provider: string,
    model: string,
    baseUrl: string | undefined,
  ) =>
    invoke<void>("set_vision_config", {
      enabled,
      provider,
      model,
      baseUrl,
    }),

  setActiveProject: (projectId: string) => invoke<void>("set_active_project", { projectId }),

  getSidecarPort: () => invoke<number | null>("get_sidecar_port"),
  pingSidecar: () => invoke<boolean>("ping_sidecar"),
  getStatusTelemetry: (filePath?: string) =>
    invoke<StatusTelemetry>(
      "get_status_telemetry",
      filePath ? { filePath } : {},
    ),
  testLlmEndpoint: (baseUrl: string) =>
    invoke<void>("test_llm_endpoint", { baseUrl }),
  restartSidecar: () => invoke<number>("restart_sidecar"),

  listRuntimeArtifacts: () =>
    invoke<RuntimeArtifactStatus[]>("list_runtime_artifacts"),
  prepareBundledRuntime: () => invoke<void>("prepare_bundled_runtime"),
  startBundledSidecar: () => invoke<number>("start_bundled_sidecar"),
  refreshRuntimeManifest: () =>
    invoke<RuntimeArtifactStatus[]>("refresh_runtime_manifest"),
  installRuntimeArtifact: (
    artifactId: string,
    sourceProvider?: RuntimeArtifactStatus["sources"][number],
    licenseAccepted?: boolean,
  ) =>
    invoke<RuntimeArtifactStatus>("install_runtime_artifact", {
      artifactId,
      sourceProvider,
      licenseAccepted,
    }),
  getLocalAiStatus: () => invoke<LocalAiStatus>("get_local_ai_status"),
  startLocalAi: (modelId: string, contextTokens?: number) =>
    invoke<LocalAiStatus>("start_local_ai", { modelId, contextTokens }),
  stopLocalAi: () => invoke<LocalAiStatus>("stop_local_ai"),
  cancelRuntimeArtifactDownload: (artifactId: string) =>
    invoke<void>("cancel_runtime_artifact_download", { artifactId }),
  /** 按用户给出的 GGUF 地址安装模型；地址由后端规范化，模型不做内容校验。 */
  installUserModel: (url: string, displayName?: string) =>
    invoke<RuntimeArtifactStatus>("install_user_model", { url, displayName }),
  removeUserModel: (artifactId: string) =>
    invoke<void>("remove_user_model", { artifactId }),

  getSearchConfig: () => invoke<SearchConfig>("get_search_config"),
  setSearchConfig: (engine: string, googleCseId?: string) =>
    invoke<void>("set_search_config", { engine, googleCseId }),

  getScienceConfig: () => invoke<boolean>("get_science_config"),
  setScienceConfig: (enabled: boolean) =>
    invoke<void>("set_science_config", { enabled }),

  getSolversConfig: () => invoke<boolean>("get_solvers_config"),
  setSolversConfig: (enabled: boolean) =>
    invoke<void>("set_solvers_config", { enabled }),

  getMaxToolRounds: () => invoke<number>("get_max_tool_rounds"),
  setMaxToolRounds: (rounds: number) =>
    invoke<void>("set_max_tool_rounds", { rounds }),

  getReflectionBeforeSave: () => invoke<boolean>("get_reflection_before_save"),
  setReflectionBeforeSave: (enabled: boolean) =>
    invoke<void>("set_reflection_before_save", { enabled }),

  searchWorkspace: (params: { text: string; limit?: number }) =>
    invoke<SearchHit[]>("search_workspace", {
      input: {
        text: params.text,
        limit: params.limit,
      },
    }),

  searchWorkspaceFiles: (query: string, projectId: string, limit = 30) =>
    invoke<WorkspaceEntry[]>("search_workspace_files", { query, projectId, limit }),

  // ── Database ──
  listDatabases: () => invoke<DatabaseMeta[]>("list_databases"),

  createDatabase: (name: string, description?: string) => invoke<DatabaseMeta>("create_database", { name, description }),

  deleteDatabase: (dbId: string) => invoke<void>("delete_database", { dbId }),

  renameDatabase: (dbId: string, newName: string) => invoke<void>("rename_database", { dbId, newName }),
  renameTable: (dbId: string, oldName: string, newName: string) => invoke<void>("rename_table", { dbId, oldName, newName }),
  modifyTableSchema: (dbId: string, oldTableName: string, newTableName: string, columns: ModifyColumnDef[]) =>
    invoke<void>("modify_table_schema", { dbId, oldTableName, newTableName, columns }),

  createTable: (dbId: string, tableName: string, description?: string, columns?: ColumnDef[]) =>
    invoke<TableMeta>("create_table", { dbId, tableName, description, columns }),

  listTables: (dbId: string) => invoke<TableMeta[]>("list_tables", { dbId }),

  dropTable: (dbId: string, tableName: string) => invoke<void>("drop_table", { dbId, tableName }),

  addColumn: (dbId: string, tableName: string, column: ColumnDef) =>
    invoke<void>("add_column", { dbId, tableName, column }),

  removeColumn: (dbId: string, tableName: string, columnName: string) =>
    invoke<void>("remove_column", { dbId, tableName, columnName }),

  insertRows: (dbId: string, tableName: string, rows: Record<string, unknown>[]) =>
    invoke<string[]>("insert_rows", { dbId, tableName, rows }),

  updateRow: (dbId: string, tableName: string, rowId: string, values: Record<string, unknown>) =>
    invoke<void>("update_row", { dbId, tableName, rowId, values }),

  updateRows: (dbId: string, tableName: string, updates: Record<string, unknown>[]) =>
    invoke<number>("update_rows", { dbId, tableName, updates }),

  deleteRows: (dbId: string, tableName: string, rowIds: string[]) =>
    invoke<void>("delete_rows", { dbId, tableName, rowIds }),

  listRows: (dbId: string, tableName: string, pagination?: PaginationParams) =>
    invoke<PaginatedRows>("list_rows", { dbId, tableName, pagination }),

  importCsv: (dbId: string, tableName: string, filePath: string, createNew?: boolean) =>
    invoke<ImportResult>("import_csv", { dbId, tableName, filePath, createNew }),

  queryRaw: (dbId: string, sql: string) => invoke<QueryResult>("query_raw", { dbId, sql }),

  // ── Project Workspace ──
  listProjects: () => invoke<ProjectSummary[]>("list_projects"),

  getProject: (projectId: string) => invoke<ProjectDetail>("get_project", { projectId }),

  createProject: (input: CreateProjectInput) =>
    invoke<ProjectDetail>("create_project", { input }),

  openProjectWorkspace: (path: string) =>
    invoke<ProjectSummary>("open_project_workspace", { path }),

  updateProject: (
    projectId: string,
    input: {
      title?: string;
      kind?: string;
      goal?: string;
      audience?: string;
      targetScale?: string;
      deadline?: string | null;
      description?: string;
      stage?: string;
      status?: string;
    },
  ) => invoke<ProjectSummary>("update_project", { projectId, input }),

  archiveProject: (projectId: string) => invoke<void>("archive_project", { projectId }),

  deleteProject: (projectId: string) => invoke<void>("delete_project", { projectId }),

  createDeliverableNode: (
    projectId: string,
    input: {
      title: string;
      parentId?: string | null;
      status?: string;
      notePath?: string | null;
      blockRef?: string | null;
      summary?: string | null;
    },
  ) => invoke<DeliverableNode>("create_deliverable_node", { projectId, input }),

  updateDeliverableNode: (
    projectId: string,
    nodeId: string,
    input: {
      title?: string;
      status?: string;
      notePath?: string | null;
      blockRef?: string | null;
      summary?: string | null;
      parentId?: string | null;
    },
  ) => invoke<DeliverableNode>("update_deliverable_node", { projectId, nodeId, input }),

  deleteDeliverableNode: (projectId: string, nodeId: string) =>
    invoke<void>("delete_deliverable_node", { projectId, nodeId }),

  reorderDeliverableNodes: (
    projectId: string,
    input: { parentId?: string | null; orderedIds: string[] },
  ) => invoke<DeliverableNode[]>("reorder_deliverable_nodes", { projectId, input }),

  createProjectRequirement: (
    projectId: string,
    input: CreateRequirementInput,
  ) => invoke<RequirementItem>("create_project_requirement", { projectId, input }),

  updateProjectRequirement: (
    projectId: string,
    requirementId: string,
    input: UpdateRequirementInput,
  ) => invoke<RequirementItem>("update_project_requirement", { projectId, requirementId, input }),

  deleteProjectRequirement: (projectId: string, requirementId: string) =>
    invoke<void>("delete_project_requirement", { projectId, requirementId }),

  reorderProjectRequirements: (
    projectId: string,
    input: { parentId?: string | null; orderedIds: string[] },
  ) => invoke<RequirementItem[]>("reorder_project_requirements", { projectId, input }),

  addNoteMaterial: (
    projectId: string,
    input: { notePath: string; title?: string; tags?: string[]; linkedNodeIds?: string[] },
  ) => invoke<MaterialItem>("add_note_material", { projectId, input }),

  importProjectMaterial: (
    projectId: string,
    input: { sourcePath: string; title?: string; tags?: string[]; linkedNodeIds?: string[] },
  ) => invoke<MaterialItem>("import_project_material", { projectId, input }),

  updateMaterial: (
    projectId: string,
    materialId: string,
    input: {
      title?: string;
      tags?: string[];
      citeStatus?: string;
      linkedNodeIds?: string[];
    },
  ) => invoke<MaterialItem>("update_material", { projectId, materialId, input }),

  deleteMaterial: (projectId: string, materialId: string) =>
    invoke<void>("delete_material", { projectId, materialId }),

  upsertContextType: (
    projectId: string,
    input: { key: string; label: string; icon?: string; color?: string },
  ) => invoke<ContextTypeDef>("upsert_context_type", { projectId, input }),

  renameContextType: (
    projectId: string,
    key: string,
    newKey?: string,
    newLabel?: string,
  ) => invoke<ContextTypeDef>("rename_context_type", { projectId, key, newKey, newLabel }),

  deleteContextType: (projectId: string, key: string) =>
    invoke<void>("delete_context_type", { projectId, key }),

  createContextItem: (
    projectId: string,
    input: {
      typeKey: string;
      title: string;
      content?: string;
      tags?: string[];
      status?: string;
      linkedNodeIds?: string[];
      coverPath?: string | null;
      sourceMaterialIds?: string[];
    },
  ) => invoke<ContextItem>("create_context_item", { projectId, input }),

  updateContextItem: (
    projectId: string,
    itemId: string,
    input: {
      typeKey?: string;
      title?: string;
      content?: string;
      tags?: string[];
      status?: string;
      linkedNodeIds?: string[];
      coverPath?: string | null;
      sourceMaterialIds?: string[];
    },
  ) => invoke<ContextItem>("update_context_item", { projectId, itemId, input }),

  deleteContextItem: (projectId: string, itemId: string) =>
    invoke<void>("delete_context_item", { projectId, itemId }),

  createProjectTask: (
    projectId: string,
    input: {
      title: string;
      description?: string;
      status?: string;
      priority?: number;
      dueAt?: string | null;
      checklist?: ChecklistItem[];
      links?: TaskLink[];
    },
  ) => invoke<ProjectTask>("create_project_task", { projectId, input }),

  updateProjectTask: (
    projectId: string,
    taskId: string,
    input: {
      title?: string;
      description?: string;
      status?: string;
      priority?: number;
      dueAt?: string | null;
      planRunId?: string | null;
      checklist?: ChecklistItem[];
      links?: TaskLink[];
    },
  ) => invoke<ProjectTask>("update_project_task", { projectId, taskId, input }),

  deleteProjectTask: (projectId: string, taskId: string) =>
    invoke<void>("delete_project_task", { projectId, taskId }),

  createMilestone: (projectId: string, title: string, description?: string, dueAt?: string | null) =>
    invoke<Milestone>("create_milestone", { projectId, title, description, dueAt }),

  updateMilestone: (
    projectId: string,
    milestoneId: string,
    input: { title?: string; description?: string; status?: string; dueAt?: string | null },
  ) => invoke<Milestone>("update_milestone", { projectId, milestoneId, input }),

  deleteMilestone: (projectId: string, milestoneId: string) =>
    invoke<void>("delete_milestone", { projectId, milestoneId }),

  createProjectWhiteboard: (projectId: string, input: CreateWhiteboardInput) =>
    invoke<Whiteboard>("create_project_whiteboard", { projectId, input }),

  updateProjectWhiteboard: (
    projectId: string,
    whiteboardId: string,
    input: UpdateWhiteboardInput
  ) => invoke<Whiteboard>("update_project_whiteboard", { projectId, whiteboardId, input }),

  deleteProjectWhiteboard: (projectId: string, whiteboardId: string) =>
    invoke<void>("delete_project_whiteboard", { projectId, whiteboardId }),

  assignProjectTaskToAgent: (
    projectId: string,
    taskId: string,
    input: { sessionId: string; planRunId?: string | null },
  ) =>
    invoke<{
      grant: {
        id: string;
        taskId: string;
        sessionId: string;
        status: string;
      };
      taskStatus: string;
      reused: boolean;
    }>("assign_project_task_to_agent", { projectId, taskId, input }),

  acceptProjectTaskReview: (projectId: string, taskId: string) =>
    invoke<string>("accept_project_task_review", { projectId, taskId }),

  revokeProjectTaskDelegation: (projectId: string, taskId: string) =>
    invoke<number>("revoke_project_task_delegation", { projectId, taskId }),

  listDevLog: (
    projectId: string,
    options?: {
      kind?: string;
      excludeKind?: string;
      query?: string;
      limit?: number;
      before?: string;
    },
  ) =>
    invoke<DevLogEntry[]>("list_dev_log", {
      projectId,
      kind: options?.kind ?? null,
      excludeKind: options?.excludeKind ?? null,
      query: options?.query ?? null,
      limit: options?.limit ?? null,
      before: options?.before ?? null,
    }),
};
