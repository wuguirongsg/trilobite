import { invoke } from "@tauri-apps/api/core";
import type {
  AnnotationStatus,
  AppConfig,
  ColumnDef,
  DatabaseMeta,
  GitCommit,
  GitStatus,
  ImportResult,
  Note,
  NoteAnnotation,
  NoteAnnotationPayload,
  NoteAsset,
  NoteCommitInfo,
  NoteInput,
  NoteMetadata,
  NoteLinkGraph,
  PaginatedRows,
  PaginationParams,
  QueryResult,
  SearchHit,
  SyncResult,
  TableMeta,
  TrashNote,
  VaultInfo,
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
  ProjectChangeProposal,
  ProjectTask,
  TaskLink,
  ChecklistItem,
  Milestone,
  Whiteboard,
  CreateWhiteboardInput,
  UpdateWhiteboardInput,
} from "../types";

export interface IngestOptions {
  folder?: string;
}

export interface ActiveLlm {
  provider: string;
  model: string;
  base_url?: string;
  reasoning_effort: ReasoningEffort;
  max_output_tokens?: number;
  temperature?: number;
}

export interface LlmProfile {
  model: string;
  base_url?: string;
  reasoning_effort: ReasoningEffort;
  max_output_tokens?: number;
  temperature?: number;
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

export interface SearchConfig {
  engine: string;
  google_cse_id: string;
}

export interface RuntimeArtifactStatus {
  id: string;
  kind: "sidecar" | "llama_cpp" | "model" | "chromium";
  version: string;
  target: string;
  installed: boolean;
  verification_pending: boolean;
  path?: string;
  /** 由已签名 catalog 声明的可选镜像；不能传入任意 URL。 */
  sources: ("ink_note" | "hugging_face" | "model_scope" | "mirror")[];
  license_url: string;
  license_acceptance_required: boolean;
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
  listNotes: (folder?: string) =>
    invoke<NoteMetadata[]>("list_notes", { folder }),

  getNoteLinkGraph: () => invoke<NoteLinkGraph>("get_note_link_graph"),

  getNote: (id: string) => invoke<Note>("get_note", { id }),

  saveNote: (note: NoteInput) => invoke<Note>("save_note", { note }),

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

  /** 通过本地文件路径把视频拷贝到 vault（fs::copy，不走 IPC 字节传输）。 */
  saveVideo: (sourcePath: string) =>
    invoke<NoteAsset>("save_video", { sourcePath }),


  savePasteImage: (bytes: number[], extension: string) =>
    invoke<string>("save_paste_image", { bytes, extension }),

  readImageDataUrl: (path: string) =>
    invoke<string>("read_image_data_url", { path }),

  readReferenceFileBytes: (path: string) =>
    invoke<number[]>("read_reference_file_bytes", { path }),

  stageReferenceFile: (path: string) =>
    invoke<string>("stage_reference_file", { path }),

  prepareReferenceHtml: (path: string) =>
    invoke<string>("prepare_reference_html", { path }),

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
  ) =>
    invoke<string>("resolve_asset_path", {
      relativePath,
      noteId,
      draftFolder,
    }),

  resolveAssetPaths: (
    requests: { relative_path: string; note_id?: string; draft_folder?: string }[],
  ) =>
    invoke<{ resolved_path: string | null; error: string | null }[]>("resolve_asset_paths", {
      requests,
    }),

  listVaultResources: () => invoke<VaultResource[]>("list_vault_resources"),

  listWorkspaceDir: (path?: string) =>
    invoke<WorkspaceEntry[]>("list_workspace_dir", { path: path ?? null }),
  readWorkspaceFile: (path: string) =>
    invoke<string>("read_workspace_file", { path }),
  writeWorkspaceFile: (path: string, content: string) =>
    invoke<void>("write_workspace_file", { path, content }),
  resolveWorkspacePath: (path: string) =>
    invoke<string>("resolve_workspace_path", { path }),
  ackAppAction: (input: {
    actionId: string;
    status: string;
    code: string;
    summary: string;
    result?: Record<string, unknown>;
  }) => invoke<unknown>("ack_app_action", { input }),
  listPendingAppActions: () => invoke<unknown[]>("list_pending_app_actions"),
  reportAppUiState: (snapshot: {
    bridgeConnected: boolean;
    view: string | null;
    currentFile: string | null;
    pendingUnsavedDecision: boolean | null;
    settingsTab: string | null;
  }) => invoke<void>("report_app_ui_state", { snapshot }),

  openVaultResource: (relativePath: string, noteId?: string, draftFolder?: string) =>
    invoke<void>("open_vault_resource", { relativePath, noteId, draftFolder }),

  deleteVaultResource: (relativePath: string) =>
    invoke<void>("delete_vault_resource", { relativePath }),

  saveNoteAnnotation: (
    noteId: string,
    contentHash: string,
    json: string,
    svg: string,
    annotationId?: string,
    status?: AnnotationStatus,
  ) =>
    invoke<NoteAnnotation>("save_note_annotation", {
      input: {
        note_id: noteId,
        annotation_id: annotationId,
        content_hash: contentHash,
        json,
        svg,
        status,
      },
    }),

  getNoteAnnotation: (noteId: string) =>
    invoke<NoteAnnotationPayload | null>("get_note_annotation", { noteId }),

  getAnnotationSvgContent: (svgAbsPath: string) =>
    invoke<string | null>("get_annotation_svg_content", { svgAbsPath }),

  deleteNote: (id: string) => invoke<void>("delete_note", { id }),

  moveNote: (id: string, targetFolder: string) =>
    invoke<string>("move_note", { id, targetFolder }),

  createFolder: (path: string) =>
    invoke<void>("create_folder", { path }),

  listFolders: () =>
    invoke<string[]>("list_folders"),

  deleteFolder: (path: string) =>
    invoke<void>("delete_folder", { path }),

  renameFolder: (oldPath: string, newName: string) =>
    invoke<void>("rename_folder", { oldPath, newName }),

  moveFolder: (folderPath: string, targetParent: string) =>
    invoke<void>("move_folder", { folderPath, targetParent }),

  listTrash: () =>
    invoke<TrashNote[]>("list_trash"),

  restoreFromTrash: (trashId: string) =>
    invoke<NoteMetadata>("restore_from_trash", { trashId }),

  purgeTrashNote: (trashId: string) =>
    invoke<void>("purge_trash_note", { trashId }),

  gitStatus: () => invoke<GitStatus>("git_status"),

  gitPush: () => invoke<void>("git_push"),

  gitPushTo: (remote: string, branch: string) =>
    invoke<{ ok: boolean; message: string }>("git_push_to", { remote, branch }),

  gitSetRemote: (name: string, url: string) =>
    invoke<void>("git_set_remote", { name, url }),

  gitListRemotes: () =>
    invoke<Array<{ name: string; url: string }>>("git_list_remotes"),

  gitHasRemote: () => invoke<boolean>("git_has_remote"),

  gitCommitAll: (message?: string) =>
    invoke<GitStatus>("git_commit_all", { message }),

  gitSync: () => invoke<SyncResult>("git_sync"),
  gitForcePush: () => invoke<void>("git_force_push"),

  gitLog: (limit?: number, offset?: number) =>
    invoke<GitCommit[]>("git_log", { limit, offset }),

  gitSetCred: (kind: string, value?: string) =>
    invoke<void>("git_set_cred", { kind, value }),

  gitGetCredKind: () => invoke<string>("git_get_cred_kind"),

  setGitConfig: (params: {
    remote?: string;
    branch?: string;
    autoCommitIntervalMinutes?: number;
    autoPushIntervalMinutes?: number;
    sshKeyPath?: string | null;
  }) =>
    invoke<void>("set_git_config", {
      remote: params.remote,
      branch: params.branch,
      autoCommitIntervalMinutes: params.autoCommitIntervalMinutes,
      autoPushIntervalMinutes: params.autoPushIntervalMinutes,
      sshKeyPath: params.sshKeyPath,
    }),

  ingestUrl: (url: string, options?: IngestOptions) =>
    invoke<Note>("ingest_url", { url, options }),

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
    invoke<Record<string, LlmProfile>>("get_llm_profiles"),

  saveLlmProfile: (
    provider: string,
    model: string,
    baseUrl?: string,
    options: LlmGenerationOptions = {},
  ) => invoke<void>("save_llm_profile", { provider, model, baseUrl, ...options }),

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

  listVaults: () => invoke<VaultInfo[]>("list_vaults"),
  addVault: (name: string, path: string) =>
    invoke<VaultInfo>("add_vault", { name, path }),
  switchVault: (id: string) => invoke<VaultInfo>("switch_vault", { id }),
  removeVault: (id: string) => invoke<void>("remove_vault", { id }),
  getActiveVault: () => invoke<VaultInfo>("get_active_vault"),

  encryptNote: (id: string, password: string) =>
    invoke<void>("encrypt_note", { id, password }),
  unlockNote: (id: string, password: string) =>
    invoke<Note>("unlock_note", { id, password }),
  lockNote: (id: string) =>
    invoke<void>("lock_note", { id }),
  decryptNote: (id: string, password: string) =>
    invoke<Note>("decrypt_note", { id, password }),

  getNoteGitLog: (id: string) =>
    invoke<NoteCommitInfo[]>("get_note_git_log", { id }),
  getNoteContentAtCommit: (id: string, commitHash: string) =>
    invoke<string>("get_note_content_at_commit", { id, commitHash }),
  purgeNoteGitHistory: (id: string) =>
    invoke<void>("purge_note_git_history", { id }),

  getSidecarPort: () => invoke<number | null>("get_sidecar_port"),
  pingSidecar: () => invoke<boolean>("ping_sidecar"),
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

  searchNotes: (params: {
    text?: string;
    tags?: string[];
    dateFrom?: number;
    dateTo?: number;
    limit?: number;
  }) =>
    invoke<SearchHit[]>("search_notes", {
      input: {
        text: params.text,
        tags: params.tags,
        date_from: params.dateFrom,
        date_to: params.dateTo,
        limit: params.limit,
      },
    }),

  searchWorkspace: (params: { text: string; limit?: number }) =>
    invoke<SearchHit[]>("search_workspace", {
      input: {
        text: params.text,
        limit: params.limit,
      },
    }),

  exportNoteMd: (id: string, savePath: string) =>
    invoke<void>("export_note_md", { id, savePath }),

  exportNoteHtml: (id: string, savePath: string, preprocessedBody?: string) =>
    invoke<void>("export_note_html", { id, savePath, preprocessedBody }),

  exportFolderZip: (folderPath: string, format: "md" | "html", savePath: string) =>
    invoke<void>("export_folder_zip", { folderPath, format, savePath }),

  exportNoteDocx: (id: string, savePath: string, preprocessedBody?: string) =>
    invoke<void>("export_note_docx", { id, savePath, preprocessedBody }),

  exportFolderDocxZip: (folderPath: string, savePath: string) =>
    invoke<void>("export_folder_docx_zip", { folderPath, savePath }),

  renderNoteForPrint: (id: string, preprocessedBody?: string) =>
    invoke<string>("render_note_for_print", { id, preprocessedBody }),

  renderFolderForPrint: (folderPath: string) =>
    invoke<string>("render_folder_for_print", { folderPath }),

  openNotePrintPreview: (id: string, preprocessedBody?: string) =>
    invoke<void>("open_note_print_preview", { id, preprocessedBody }),

  openFolderPrintPreview: (folderPath: string) =>
    invoke<void>("open_folder_print_preview", { folderPath }),

  getHwSvgContent: (noteId: string) =>
    invoke<string | null>("get_hw_svg_content", { noteId }),

  exportHwSvg: (noteId: string, savePath: string) =>
    invoke<void>("export_hw_svg", { noteId, savePath }),

  openHwPrintPreview: (noteId: string) =>
    invoke<void>("open_hw_print_preview", { noteId }),

  openHwPrintHtml: (noteId: string, svgContent: string) =>
    invoke<void>("open_hw_print_html", { noteId, svgContent }),

  /** 读取笔记元信息（body / title / paths），供前端构建 LaTeX 导出请求。 */
  getNoteLatexInfo: (id: string) =>
    invoke<{
      note_id: string;
      markdown_body: string;
      note_title: string;
      vault_root: string;
      note_dir: string;
      scratch_dir: string;
    }>("get_note_latex_info", { id }),

  /** 将 sidecar 编译产物（.tex/.pdf）拷贝到用户选定目录，返回最终保存路径。 */
  exportLatexSave: (
    texSrc: string,
    pdfSrc: string,
    saveDir: string,
    fileStem: string,
  ) =>
    invoke<{ tex_path: string; pdf_path: string }>("export_latex_save", {
      texSrc,
      pdfSrc,
      saveDir,
      fileStem,
    }),

  saveBytesToFile: (path: string, bytes: Uint8Array) =>
    invoke<void>("save_bytes_to_file", { path, bytes: Array.from(bytes) }),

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

  listProjectChangeProposals: (projectId: string, status?: string) =>
    invoke<ProjectChangeProposal[]>("list_project_change_proposals", {
      projectId,
      status: status ?? null,
    }),

  approveProjectChangeProposal: (
    projectId: string,
    proposalId: string,
    selectedIndices?: number[],
  ) =>
    invoke<ProjectChangeProposal>("approve_project_change_proposal", {
      projectId,
      proposalId,
      selectedIndices: selectedIndices ?? null,
    }),

  rejectProjectChangeProposal: (projectId: string, proposalId: string) =>
    invoke<ProjectChangeProposal>("reject_project_change_proposal", {
      projectId,
      proposalId,
    }),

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
};
