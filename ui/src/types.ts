export interface VaultInfo {
  id: string;
  name: string;
  path: string;
  active: boolean;
}

export interface NoteAsset {
  relative_path: string;
  markdown_path: string;
  absolute_path: string;
}

export interface VaultResource {
  relative_path: string;
  name: string;
  kind: "image" | "dataset" | "document";
  category: "assets" | "agent_data" | "agent_charts" | "vault_folder";
  size_bytes: number;
  modified_at: string;
}

export interface WorkspaceEntry {
  name: string;
  relativePath: string;
  kind: "file" | "dir";
  size: number;
  modified: number | null;
}

export interface LlmConfig {
  provider: string;
  model: string;
  api_key_env: string;
  base_url?: string;
}

export interface AppConfig {
  notes_dir: string;
  language: string;
  theme: "light" | "dark" | "system";
  git: {
    remote: string;
    branch: string;
    commit_message_template: string;
    ssh_key_path?: string;
  };
  llm: LlmConfig;
}

export interface SyncResult {
  pushed: number;
  pulled: number;
  auto_resolved: string[];
  message: string;
}

export interface GitStatus {
  branch: string;
  ahead: number;
  staged: number;
  modified: number;
  untracked: number;
  files: GitFileStatus[];
}

export interface GitFileStatus {
  path: string;
  status: "added" | "modified" | "deleted" | "staged";
  staged: boolean;
}

export interface GitCommit {
  hash: string;
  message: string;
  author: string;
  timestamp: number;
}

export interface SearchHit {
  id: string;
  title: string;
  tags: string[];
  updated_at: number;
  snippet: string;
}

// ── Database types ──

export interface ColumnDef {
  name: string;
  type: string;
  options: string[];
  comment?: string;
}

export interface TableMeta {
  name: string;
  description: string;
  rowCount: number;
  columns: ColumnDef[];
  /** "user" | "agent" — 表级所有权 */
  owner?: string;
}

export interface DatabaseMeta {
  id: string;
  name: string;
  description: string;
  createdAt: string;
  updatedAt: string;
  template: boolean;
  tables: TableMeta[];
}

export interface FilterCondition {
  column: string;
  operator: string;
  value: string;
}

export interface PaginationParams {
  sortColumn?: string;
  sortDirection?: string;
  page?: number;
  pageSize?: number;
  filters?: FilterCondition[];
}

export interface PaginatedRows {
  rows: Record<string, unknown>[];
  total: number;
}

export interface ImportResult {
  tableName: string;
  rowsImported: number;
  columns: ColumnDef[];
}

export interface QueryResult {
  columns: string[];
  rows: unknown[][];
  rowCount: number;
  elapsedMs: number;
}

export interface ModifyColumnDef {
  name: string;
  type: string;
  options: string[];
  comment?: string;
  originalName?: string;
}

// ── Project Workspace ──────────────────────────────────────────────────────

export type ProjectKind = "novel" | "paper" | "book" | "blank";
export type ProjectStatus = "active" | "paused" | "archived" | "done";

export interface ProjectSummary {
  id: string;
  title: string;
  kind: ProjectKind | string;
  goal: string;
  status: ProjectStatus | string;
  stage: string;
  description: string;
  audience: string;
  targetScale: string;
  deadline: string | null;
  createdAt: string;
  updatedAt: string;
  requirementCount?: number;
  taskCount?: number;
  taskDoneCount?: number;
  materialCount?: number;
  path?: string | null;
  workspaceId?: string | null;
  isActive?: boolean | null;
}

export interface ContextTypeDef {
  id: string;
  key: string;
  label: string;
  icon?: string | null;
  color?: string | null;
  sortOrder: number;
}

export interface DeliverableNode {
  id: string;
  parentId?: string | null;
  title: string;
  status: string;
  notePath?: string | null;
  blockRef?: string | null;
  summary?: string | null;
  sortOrder: number;
  children: DeliverableNode[];
}

export type RequirementPriority = "p0" | "p1" | "p2" | "p3";
export type RequirementStatus = "draft" | "planned" | "in_progress" | "accepted" | "rejected";

export interface RequirementItem {
  id: string;
  projectId: string;
  parentId?: string | null;
  reqNo: string;
  title: string;
  description: string;
  status: RequirementStatus | string;
  priority: RequirementPriority | string;
  acceptanceCriteria: string;
  sortOrder: number;
  createdAt: string;
  updatedAt: string;
  children: RequirementItem[];
}

export interface CreateRequirementInput {
  parentId?: string | null;
  reqNo?: string;
  title: string;
  description?: string;
  status?: string;
  priority?: string;
  acceptanceCriteria?: string;
  sortOrder?: number;
}

export interface UpdateRequirementInput {
  parentId?: string | null;
  reqNo?: string;
  title?: string;
  description?: string;
  status?: string;
  priority?: string;
  acceptanceCriteria?: string;
  sortOrder?: number;
}

export interface MaterialItem {
  id: string;
  sourceType: string;
  title: string;
  refPath?: string | null;
  url?: string | null;
  tags: string[];
  citeStatus: string;
  fileSize?: number | null;
  linkedNodeIds: string[];
  createdAt: string;
  updatedAt: string;
}

export interface ContextItem {
  id: string;
  typeKey: string;
  title: string;
  content: string;
  tags: string[];
  status: string;
  coverPath?: string | null;
  sourceMaterialIds: string[];
  linkedNodeIds: string[];
  createdAt: string;
  updatedAt: string;
}

export interface ChangeOperation {
  kind: string;
  targetId?: string | null;
  baseRevision?: string | null;
  before?: unknown;
  patch?: unknown;
}

export interface ProjectChangeProposal {
  id: string;
  projectId: string;
  sessionId: string;
  planRunId?: string | null;
  operations: ChangeOperation[];
  reason: string;
  status: string;
  idempotencyKey: string;
  createdAt: string;
  decidedAt?: string | null;
}

export interface TaskLink {
  linkType: string;
  targetId: string;
  blockRef?: string | null;
}

export interface ChecklistItem {
  id: string;
  text: string;
  done: boolean;
}

/** 完成合约证据引用（与 Rust EvidenceRef 同构）。 */
export interface EvidenceRef {
  kind: string;
  command?: string | null;
  exitCode?: number | null;
  at?: string | null;
  note?: string | null;
  refId?: string | null;
}

/** 完成合约状态：只前进 open → submitted → verified。 */
export type TaskCompletion = "open" | "submitted" | "verified";

export interface ProjectTask {
  id: string;
  title: string;
  description: string;
  status: string;
  priority: number;
  dueAt?: string | null;
  planRunId?: string | null;
  checklist: ChecklistItem[];
  links: TaskLink[];
  reqId?: string | null;
  /** 完成合约字段（过程模型增量 1）。 */
  evidenceKind?: string;
  completion?: TaskCompletion | string;
  evidenceRefs?: EvidenceRef[];
  createdAt: string;
  updatedAt: string;
}

/** 项目开发日志条目（append-only）。 */
export interface DevLogEntry {
  id: string;
  projectId: string;
  type: string;
  summary: string;
  detail: string;
  author: string;
  refs: string[];
  runId?: string | null;
  createdAt: string;
}

export interface Whiteboard {
  id: string;
  projectId: string;
  name: string;
  description: string;
  content: string; // JSON string of x6 graph data
  template?: string; // "blank" | "swimlane"（历史数据可能仍有 mindmap）
  createdAt: string;
  updatedAt: string;
}

export interface CreateWhiteboardInput {
  name: string;
  description?: string;
  template?: string;
}

export interface UpdateWhiteboardInput {
  name?: string;
  description?: string;
  content?: string;
}

export interface Milestone {
  id: string;
  title: string;
  description: string;
  status: string;
  dueAt?: string | null;
  sortOrder: number;
  createdAt: string;
  updatedAt: string;
}

export interface WorkspaceProfile {
  rootPath: string;
  workspaceType: string;
  indicators: string[];
  keyFiles: string[];
  topStructure: string[];
}

export interface ProjectDetail {
  project: ProjectSummary;
  workspaceProfile?: WorkspaceProfile;
  contextTypes: ContextTypeDef[];
  deliverables: DeliverableNode[];
  requirements: RequirementItem[];
  materials: MaterialItem[];
  contextItems: ContextItem[];
  tasks: ProjectTask[];
  milestones: Milestone[];
  whiteboards: Whiteboard[];
}

export interface CreateProjectInput {
  title: string;
  kind: ProjectKind | string;
  goal?: string;
  audience?: string;
  targetScale?: string;
  deadline?: string | null;
  description?: string;
  stage?: string;
  locale?: string;
  workspacePath?: string;
}
