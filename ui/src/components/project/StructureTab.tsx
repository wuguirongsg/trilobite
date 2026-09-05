import {
  ChevronDown,
  ChevronRight,
  FileText,
  GripVertical,
  IndentDecrease,
  IndentIncrease,
  MoveDown,
  MoveUp,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useT, type I18nKey } from "../../i18n";
import { api } from "../../lib/tauri";
import { useNoteStore } from "../../stores/noteStore";
import { patchAndPersistFocus } from "../../lib/projectConversation";
import { useUiStore } from "../../stores/uiStore";
import type { ContextItem, DeliverableNode, ProjectDetail } from "../../types";
import { ConfirmDialog } from "../ConfirmDialog";
import { NoteSelector } from "./NoteSelector";

const NODE_STATUSES = ["planning", "writing", "revising", "done"] as const;
type StructureDrop = { targetId: string; intent: "before" | "child" };

function enumLabel(
  t: (key: I18nKey, vars?: Record<string, string | number>) => string,
  value: string,
): string {
  const key = `project.node_status.${value}` as I18nKey;
  const label = t(key);
  return label === key ? value : label;
}

function statusTone(status: string): string {
  if (status === "done") return "bg-primary";
  if (status === "writing" || status === "revising") return "bg-amber-500";
  return "bg-outline";
}

function findNode(nodes: DeliverableNode[], id: string): DeliverableNode | null {
  for (const n of nodes) {
    if (n.id === id) return n;
    const child = findNode(n.children ?? [], id);
    if (child) return child;
  }
  return null;
}

function siblingIds(nodes: DeliverableNode[], parentId: string | null): string[] {
  if (parentId == null) return nodes.map((n) => n.id);
  const parent = findNode(nodes, parentId);
  return parent ? (parent.children ?? []).map((n) => n.id) : [];
}

export function StructureTab({
  detail,
  onChanged,
}: {
  detail: ProjectDetail;
  onChanged: () => Promise<void> | void;
}) {
  const t = useT();
  const { notes, loadNotes, openNote } = useNoteStore();
  const setView = useUiStore((s) => s.setView);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [dropTarget, setDropTarget] = useState<StructureDrop | null>(null);
  const [dragPoint, setDragPoint] = useState<{ x: number; y: number } | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  const projectId = detail.project.id;
  const selected = selectedId ? findNode(detail.deliverables, selectedId) : null;
  const dragNode = dragId ? findNode(detail.deliverables, dragId) : null;

  useEffect(() => {
    void loadNotes();
  }, [loadNotes]);

  useEffect(() => {
    // Expand first level by default
    setExpanded(new Set(detail.deliverables.map((n) => n.id)));
  }, [detail.project.id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function refresh() {
    await onChanged();
  }

  async function addChild(parentId: string | null) {
    setBusy(true);
    setError(null);
    try {
      const node = await api.createDeliverableNode(projectId, {
        title: t("project.structure.new_child"),
        parentId,
        status: "planning",
      });
      await refresh();
      setSelectedId(node.id);
      if (parentId) {
        setExpanded((prev) => new Set(prev).add(parentId));
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeNode(nodeId: string) {
    setBusy(true);
    setError(null);
    try {
      await api.deleteDeliverableNode(projectId, nodeId);
      if (selectedId === nodeId) setSelectedId(null);
      setPendingDeleteId(null);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveNode(patch: {
    title?: string;
    status?: string;
    notePath?: string | null;
    summary?: string | null;
  }) {
    if (!selectedId) return;
    setBusy(true);
    setError(null);
    try {
      await api.updateDeliverableNode(projectId, selectedId, patch);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function updateLinkedContext(newContextIds: string[]) {
    if (!selectedId) return;
    setBusy(true);
    setError(null);
    try {
      const promises: Promise<unknown>[] = [];
      for (const c of detail.contextItems) {
        const isCurrentlyLinked = c.linkedNodeIds.includes(selectedId);
        const shouldBeLinked = newContextIds.includes(c.id);
        if (shouldBeLinked && !isCurrentlyLinked) {
          promises.push(
            api.updateContextItem(projectId, c.id, {
              linkedNodeIds: [...c.linkedNodeIds, selectedId],
            })
          );
        } else if (!shouldBeLinked && isCurrentlyLinked) {
          promises.push(
            api.updateContextItem(projectId, c.id, {
              linkedNodeIds: c.linkedNodeIds.filter((id) => id !== selectedId),
            })
          );
        }
      }
      await Promise.all(promises);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function onDropReorder(targetId: string, intent: StructureDrop["intent"]) {
    if (!dragId || dragId === targetId) {
      setDragId(null);
      return;
    }
    const dragNode = findNode(detail.deliverables, dragId);
    const targetNode = findNode(detail.deliverables, targetId);
    if (!dragNode || !targetNode) {
      setDragId(null);
      return;
    }
    const targetParent = intent === "child" ? targetId : (targetNode.parentId ?? null);
    // Dropping before a node uses that node's nesting level. A node must never
    // be moved into its own subtree, otherwise the persisted tree would cycle.
    if (findNode([dragNode], targetId)) {
      setDragId(null);
      return;
    }
    const ids = siblingIds(detail.deliverables, targetParent).filter((id) => id !== dragId);
    const targetIndex = intent === "child" ? ids.length : ids.indexOf(targetId);
    if (targetIndex < 0) return;
    ids.splice(targetIndex, 0, dragId);
    setBusy(true);
    setError(null);
    try {
      if (intent === "child") setExpanded((prev) => new Set(prev).add(targetId));
      await api.reorderDeliverableNodes(projectId, { parentId: targetParent, orderedIds: ids });
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
      setDragId(null);
      setDropTarget(null);
      setDragPoint(null);
    }
  }

  useEffect(() => {
    if (!dragId) return;
    const previousUserSelect = document.body.style.userSelect;
    const preventSelection = (event: Event) => event.preventDefault();
    document.body.style.userSelect = "none";
    document.addEventListener("selectstart", preventSelection);
    const getDrop = (event: PointerEvent): StructureDrop | null => {
      const el = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>("[data-project-node-id]");
      if (!el) return null;
      const targetId = el.dataset.projectNodeId;
      if (!targetId || targetId === dragId) return null;
      const depth = Number(el.dataset.projectNodeDepth ?? "0");
      const childThreshold = el.getBoundingClientRect().left + 42 + depth * 14;
      return { targetId, intent: event.clientX >= childThreshold ? "child" : "before" };
    };
    const onMove = (event: PointerEvent) => {
      setDragPoint({ x: event.clientX, y: event.clientY });
      setDropTarget(getDrop(event));
    };
    const onUp = (event: PointerEvent) => {
      const drop = getDrop(event);
      if (drop) void onDropReorder(drop.targetId, drop.intent);
      else {
        setDragId(null);
        setDropTarget(null);
        setDragPoint(null);
      }
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp, { once: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.userSelect = previousUserSelect;
      document.removeEventListener("selectstart", preventSelection);
    };
  }, [dragId, detail.deliverables]); // drag lifecycle intentionally owns the window listeners

  async function moveSelected(parentId: string | null, targetId?: string) {
    if (!selectedId) return;
    const ids = siblingIds(detail.deliverables, parentId).filter((id) => id !== selectedId);
    const insertAt = targetId ? Math.max(0, ids.indexOf(targetId)) : ids.length;
    ids.splice(insertAt, 0, selectedId);
    setBusy(true);
    setError(null);
    try {
      await api.reorderDeliverableNodes(projectId, { parentId, orderedIds: ids });
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  const selectedSiblings = selected ? siblingIds(detail.deliverables, selected.parentId ?? null) : [];
  const selectedIndex = selected ? selectedSiblings.indexOf(selected.id) : -1;
  const selectedParent = selected?.parentId ? findNode(detail.deliverables, selected.parentId) : null;

  const linkedContext = useMemo(() => {
    if (!selected) return [] as ContextItem[];
    return detail.contextItems.filter((c) => c.linkedNodeIds.includes(selected.id));
  }, [detail.contextItems, selected]);

  return (
    <div className="space-y-3">
      <p className="text-xs text-on-surface-variant/55">{t("project.structure.drag_hint")}</p>
      {error && (
        <div className="rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-sm text-error">{error}</div>
      )}

      <div className="grid min-h-[480px] grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest flex flex-col overflow-hidden">
          <div className="px-3 py-2 border-b border-outline-variant/15 flex items-center justify-between">
            <span className="text-sm font-medium text-on-surface">{t("project.structure.title")}</span>
            <button
              type="button"
              disabled={busy}
              onClick={() => void addChild(null)}
              className="h-8 px-2.5 rounded-lg text-xs text-primary hover:bg-primary/10 inline-flex items-center gap-1"
            >
              <Plus size={13} />
              {t("project.structure.new_root")}
            </button>
          </div>
          <div className="flex-1 overflow-y-auto p-2 space-y-0.5">
            {detail.deliverables.length === 0 ? (
              <div className="px-3 py-8 text-sm text-on-surface-variant/50 text-center">
                {t("project.list_empty_hint")}
              </div>
            ) : (
              detail.deliverables.map((node) => (
                <TreeRow
                  key={node.id}
                  node={node}
                  depth={0}
                  selectedId={selectedId}
                  expanded={expanded}
                  dragId={dragId}
                  dropTarget={dropTarget}
                  onSelect={(id) => {
                    setSelectedId(id);
                    const node = findNode(detail.deliverables, id);
                    void patchAndPersistFocus({
                      chapterId: id,
                      chapterTitle: node?.title ?? null,
                    });
                  }}
                  onToggle={(id) => {
                    setExpanded((prev) => {
                      const next = new Set(prev);
                      if (next.has(id)) next.delete(id);
                      else next.add(id);
                      return next;
                    });
                  }}
                  onDragStart={(id, point) => {
                    setDragId(id);
                    setDropTarget(null);
                    setDragPoint(point);
                  }}
                  statusLabel={(s) => enumLabel(t, s)}
                  dropLabel={(node, intent) => intent === "child"
                    ? t("project.structure.drop_as_child", { title: node.title })
                    : t("project.structure.drop_before", { title: node.title })}
                  dragTitle={dragNode?.title ?? null}
                />
              ))
            )}
          </div>
        </div>

        <div className="max-h-[820px] min-h-0 rounded-xl border border-outline-variant/20 bg-surface-container-lowest p-4 flex flex-col xl:sticky xl:top-0">
          <div className="text-sm font-medium text-on-surface">{t("project.structure.inspector")}</div>
          {!selected ? (
            <p className="mt-6 text-sm text-on-surface-variant/50">{t("project.structure.no_selection")}</p>
          ) : (
            <div className="mt-4 space-y-3 flex-1 overflow-y-auto">
              <label className="block">
                <span className="text-xs text-on-surface-variant/55">{t("project.structure.node_title")}</span>
                <input
                  key={`title-${selected.id}-${selected.title}`}
                  defaultValue={selected.title}
                  disabled={busy}
                  onBlur={(e) => {
                    const title = e.target.value.trim();
                    if (title && title !== selected.title) void saveNode({ title });
                  }}
                  className="mt-1 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm focus:outline-none focus:border-primary/45"
                />
              </label>

              <label className="block">
                <span className="text-xs text-on-surface-variant/55">{t("project.structure.status")}</span>
                <select
                  value={selected.status}
                  disabled={busy}
                  onChange={(e) => void saveNode({ status: e.target.value })}
                  className="mt-1 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm focus:outline-none focus:border-primary/45"
                >
                  {NODE_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {enumLabel(t, s)}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="text-xs text-on-surface-variant/55">{t("project.structure.note")}</span>
                <NoteSelector
                  notes={notes}
                  value={selected.notePath}
                  onChange={(noteId) => void saveNode({ notePath: noteId })}
                  placeholder={t("project.structure.pick_note")}
                  disabled={busy}
                  className="mt-1 w-full h-9 rounded-lg border border-outline-variant/25 bg-surface px-3 text-sm focus:outline-none focus:border-primary/45 hover:bg-surface-container/30"
                  align="right"
                />
              </label>

              <label className="block">
                <span className="text-xs text-on-surface-variant/55">{t("project.structure.summary")}</span>
                <textarea
                  key={`summary-${selected.id}`}
                  defaultValue={selected.summary ?? ""}
                  disabled={busy}
                  rows={5}
                  onBlur={(e) => {
                    const summary = e.target.value;
                    if (summary !== (selected.summary ?? "")) void saveNode({ summary });
                  }}
                  className="mt-1 w-full resize-none rounded-lg border border-outline-variant/25 bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary/45"
                />
              </label>

              <div>
                <div className="text-xs text-on-surface-variant/55">{t("project.structure.linked_context")}</div>
                {linkedContext.length > 0 && (
                  <div className="mt-1.5 flex flex-wrap gap-1.5 mb-2">
                    {linkedContext.map((c) => (
                      <span
                        key={c.id}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-primary/10 text-primary text-2xs"
                      >
                        {c.title}
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => {
                            const newIds = linkedContext.filter((item) => item.id !== c.id).map((item) => item.id);
                            void updateLinkedContext(newIds);
                          }}
                          className="hover:text-error rounded ml-0.5"
                          title={t("project.structure.unlink_note")}
                        >
                          <X size={11} />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
                <div className="mt-1 max-h-36 overflow-y-auto rounded-lg border border-outline-variant/25 bg-surface p-1.5 space-y-0.5">
                  {detail.contextItems.length === 0 ? (
                    <div className="px-2 py-1 text-2xs text-on-surface-variant/40">
                      {t("project.context.empty")}
                    </div>
                  ) : (
                    detail.contextItems.map((c) => {
                      const isChecked = c.linkedNodeIds.includes(selected.id);
                      const typeLabelStr = detail.contextTypes.find((ct) => ct.key === c.typeKey)?.label ?? c.typeKey;
                      return (
                        <label
                          key={c.id}
                          className={`flex items-center gap-2 px-2 py-1 rounded text-xs cursor-pointer hover:bg-surface-container ${
                            isChecked ? "font-medium text-primary bg-primary/5" : "text-on-surface"
                          }`}
                        >
                          <input
                            type="checkbox"
                            checked={isChecked}
                            disabled={busy}
                            onChange={() => {
                              const newIds = isChecked
                                ? linkedContext.filter((item) => item.id !== c.id).map((item) => item.id)
                                : [...linkedContext.map((item) => item.id), c.id];
                              void updateLinkedContext(newIds);
                            }}
                            className="rounded border-outline-variant/30 text-primary focus:ring-primary"
                          />
                          <span className="truncate flex-1">{c.title}</span>
                          <span className="text-2xs text-on-surface-variant/45">{typeLabelStr}</span>
                        </label>
                      );
                    })
                  )}
                </div>
              </div>

              <div className="pt-2 flex flex-wrap gap-2">
                <button type="button" disabled={busy || selectedIndex <= 0} onClick={() => void moveSelected(selected.parentId ?? null, selectedSiblings[selectedIndex - 1])} title={t("project.structure.move_up")} className="h-9 px-2 rounded-lg border border-outline-variant/25 disabled:opacity-40"><MoveUp size={14} /></button>
                <button type="button" disabled={busy || selectedIndex < 0 || selectedIndex >= selectedSiblings.length - 1} onClick={() => void moveSelected(selected.parentId ?? null, selectedSiblings[selectedIndex + 1])} title={t("project.structure.move_down")} className="h-9 px-2 rounded-lg border border-outline-variant/25 disabled:opacity-40"><MoveDown size={14} /></button>
                <button type="button" disabled={busy || selectedIndex <= 0} onClick={() => void moveSelected(selectedSiblings[selectedIndex - 1])} title={t("project.structure.indent")} className="h-9 px-2 rounded-lg border border-outline-variant/25 disabled:opacity-40"><IndentIncrease size={14} /></button>
                <button type="button" disabled={busy || !selectedParent} onClick={() => void moveSelected(selectedParent?.parentId ?? null, selectedParent?.id)} title={t("project.structure.outdent")} className="h-9 px-2 rounded-lg border border-outline-variant/25 disabled:opacity-40"><IndentDecrease size={14} /></button>
                <button
                  type="button"
                  disabled={busy || !selected.notePath}
                  onClick={() => {
                    if (!selected.notePath) return;
                    void openNote(selected.notePath);
                    setView("workspace");
                  }}
                  className="h-9 px-3 rounded-lg bg-primary text-on-primary text-xs font-medium disabled:opacity-40"
                >
                  {t("project.structure.open_note")}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void addChild(selected.id)}
                  className="h-9 px-3 rounded-lg border border-outline-variant/25 text-xs text-on-surface hover:bg-surface-container"
                >
                  {t("project.structure.new_child")}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setPendingDeleteId(selected.id)}
                  className="h-9 px-3 rounded-lg border border-error/30 text-xs text-error hover:bg-error/5 inline-flex items-center gap-1"
                >
                  <Trash2 size={12} />
                  {t("project.structure.delete_node")}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
      {pendingDeleteId && (
        <ConfirmDialog
          title={t("common.delete_confirm_title")}
          message={t("project.structure.delete_confirm")}
          confirmLabel={t("common.delete_confirm_action")}
          cancelLabel={t("common.cancel")}
          busy={busy}
          onCancel={() => setPendingDeleteId(null)}
          onConfirm={() => void removeNode(pendingDeleteId)}
        />
      )}
      {dragNode && dragPoint && (
        <div
          className="fixed z-50 w-56 -translate-y-1/2 pointer-events-none rounded-lg border border-primary/45 bg-surface-container-lowest/95 px-3 py-2 shadow-lg motion-safe:transition-transform"
          style={{ left: dragPoint.x + 14, top: dragPoint.y + 14 }}
        >
          <div className="text-2xs text-primary">{t("project.structure.dragging")}</div>
          <div className="mt-0.5 truncate text-sm text-on-surface">{dragNode.title}</div>
        </div>
      )}
    </div>
  );
}

function TreeRow({
  node,
  depth,
  selectedId,
  expanded,
  dragId,
  dropTarget,
  onSelect,
  onToggle,
  onDragStart,
  statusLabel,
  dropLabel,
  dragTitle,
}: {
  node: DeliverableNode;
  depth: number;
  selectedId: string | null;
  expanded: Set<string>;
  dragId: string | null;
  dropTarget: StructureDrop | null;
  onSelect: (id: string) => void;
  onToggle: (id: string) => void;
  onDragStart: (id: string, point: { x: number; y: number }) => void;
  statusLabel: (status: string) => string;
  dropLabel: (node: DeliverableNode, intent: StructureDrop["intent"]) => string;
  dragTitle: string | null;
}) {
  const hasChildren = (node.children?.length ?? 0) > 0;
  const isOpen = expanded.has(node.id);
  const selected = selectedId === node.id;

  return (
    <div className={depth > 0 ? "relative before:absolute before:bottom-0 before:left-[15px] before:top-0 before:border-l before:border-outline-variant/25" : ""}>
      {dropTarget?.targetId === node.id && dropTarget.intent === "before" && (
        <StructureDropPlaceholder depth={depth} label={dropLabel(node, dropTarget.intent)} title={dragTitle} />
      )}
      <div
        data-project-node-id={node.id}
        data-project-node-depth={depth}
        onClick={() => onSelect(node.id)}
        className={`group flex items-center gap-1 rounded-lg px-1.5 py-1.5 cursor-pointer transition-colors ${
          selected ? "bg-primary/10 text-on-surface" : "hover:bg-surface-container text-on-surface"
        } ${dragId === node.id ? "opacity-30 scale-[0.98]" : ""} ${dropTarget?.targetId === node.id ? "ring-1 ring-primary/50 bg-primary/5" : ""}`}
        style={{ paddingLeft: 8 + depth * 14 }}
      >
        <span
          className="text-on-surface-variant/35 cursor-grab active:cursor-grabbing touch-none"
          onPointerDown={(e) => {
            e.stopPropagation();
            e.preventDefault();
            onDragStart(node.id, { x: e.clientX, y: e.clientY });
          }}
        >
          <GripVertical size={13} />
        </span>
        <button
          type="button"
          className="w-4 h-4 flex items-center justify-center text-on-surface-variant/45"
          onClick={(e) => {
            e.stopPropagation();
            if (hasChildren) onToggle(node.id);
          }}
        >
          {hasChildren ? (
            isOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />
          ) : (
            <span className="w-3" />
          )}
        </button>
        <span className="flex-1 min-w-0 text-sm truncate">{node.title}</span>
        {node.notePath && <FileText size={12} className="shrink-0 text-primary/65" />}
        <span className="inline-flex flex-shrink-0 items-center gap-1.5 text-2xs text-on-surface-variant/55">
          <span className={`h-1.5 w-1.5 rounded-full ${statusTone(node.status)}`} />
          {statusLabel(node.status)}
        </span>
      </div>
      {dropTarget?.targetId === node.id && (
        dropTarget.intent === "child" ? (
          <StructureDropPlaceholder depth={depth + 1} label={dropLabel(node, dropTarget.intent)} title={dragTitle} />
        ) : null
      )}
      {hasChildren && isOpen &&
        node.children.map((child) => (
          <TreeRow
            key={child.id}
            node={child}
            depth={depth + 1}
            selectedId={selectedId}
            expanded={expanded}
            dragId={dragId}
            dropTarget={dropTarget}
            onSelect={onSelect}
            onToggle={onToggle}
            onDragStart={onDragStart}
            statusLabel={statusLabel}
            dropLabel={dropLabel}
            dragTitle={dragTitle}
          />
        ))}
    </div>
  );
}

function StructureDropPlaceholder({ depth, label, title }: { depth: number; label: string; title: string | null }) {
  return (
    <div className="relative h-1 border-t-2 border-dashed border-primary/70" style={{ marginLeft: 8 + depth * 14 }}>
      <div className="absolute left-0 -top-5 max-w-[280px] truncate rounded bg-primary px-1.5 py-0.5 text-2xs text-on-primary shadow-sm">
        {label} · {title}
      </div>
    </div>
  );
}
