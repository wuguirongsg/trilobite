export type NoteColor = "red" | "orange" | "yellow" | "green" | "cyan" | "blue" | "purple" | "gray";
export type PaperStyle = "lined" | "grid" | "dot" | "cornell";
export type PageMode = "single" | "multi";
export type NoteType = "handwriting";

export interface FrontMatter {
  title: string;
  date?: string;
  created_at?: string;
  source?: string;
  source_type: "manual" | "webpage" | "video";
  tags?: string[];
  color?: NoteColor;
  paper?: PaperStyle;
  auto_generated: boolean;
  summary?: string;
  blocknote_content?: string;
  annotation?: NoteAnnotation;
  encrypted?: boolean;
  page_mode?: PageMode;
  note_type?: NoteType;
}

export type AnnotationStatus = "valid" | "invalid";

export interface NoteAnnotation {
  id: string;
  status: AnnotationStatus;
  content_hash: string;
  json_path: string;
  svg_path: string;
  created_at: string;
  updated_at: string;
}

export interface AnnotationPoint {
  x: number;
  y: number;
  p?: number;
  t: number;
}

export interface AnnotationBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface AnnotationStroke {
  id: string;
  tool: "pen" | "highlighter" | "line" | "arrow" | "rectangle" | "ellipse" | "text" | "plaintext" | "curve" | "image" | "table";
  lineStyle?: "solid" | "dashed" | "wavy";
  color: string;
  width: number;
  opacity: number;
  points: AnnotationPoint[];
  box?: AnnotationBox;
  text?: string;
  fontSize?: number;
  fontWeight?: "normal" | "bold";
  fontFamily?: string;
  rotation?: number;
  src?: string;
  /** 由手写工具栏插入的 Tabler 图标名；用于主题色和线宽的后续编辑。 */
  iconName?: string;
  borderColor?: string;
  borderStyle?: "solid" | "dashed" | "dotted" | "none";
  borderWidth?: number;
  backgroundColor?: string;
  backgroundStyle?: "none" | "solid" | "grid" | "slash";
  tableRows?: number;
  tableCols?: number;
  tableData?: string[][];
}

export interface AnnotationDocument {
  version: 1;
  note_id: string;
  annotation_id: string;
  content_hash: string;
  canvas: {
    coordinate_space: "editor-content";
    base_width: number;
    content_height: number;
  };
  strokes: AnnotationStroke[];
}

export interface NoteAnnotationPayload {
  annotation: NoteAnnotation;
  json: string;
}

export interface VaultInfo {
  id: string;
  name: string;
  path: string;
  active: boolean;
}

export interface NoteMetadata {
  id: string;
  title: string;
  path: string;
  tags: string[];
  color?: NoteColor;
  paper?: PaperStyle;
  updated_at: string;
  summary?: string;
  encrypted?: boolean;
  note_type?: NoteType;
  /** 手写批注 SVG 绝对路径，仅手写笔记有值，用于 Gallery 卡片预览 */
  annotation_svg_path?: string;
}

export interface Note {
  id: string;
  path: string;
  front_matter: FrontMatter;
  body: string;
  created_at: string;
  updated_at: string;
  is_locked?: boolean;
}

export interface NoteInput {
  id: string;
  target_folder?: string;
  front_matter: FrontMatter;
  body: string;
}

export interface NoteLinkNode {
  id: string;
  title: string;
  path: string;
  tags: string[];
}

export interface NoteLinkEdge {
  source_id: string;
  target_id: string | null;
  target: string;
  display_text: string;
}

export interface NoteLinkGraph {
  nodes: NoteLinkNode[];
  edges: NoteLinkEdge[];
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
  auto_push: boolean;
  push_interval_minutes: number;
  auto_commit_interval_minutes: number;
  auto_push_interval_minutes: number;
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

export interface TrashNote {
  trash_id: string;
  original_id: string;
  title: string;
  deleted_at: string;
  tags: string[];
  summary?: string;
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

export interface NoteCommitInfo {
  hash: string;
  short_hash: string;
  message: string;
  author: string;
  timestamp: number;
  /** true = 该提交版本为明文（存在安全风险） */
  is_plaintext: boolean;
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
  createdAt: string;
  updatedAt: string;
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
