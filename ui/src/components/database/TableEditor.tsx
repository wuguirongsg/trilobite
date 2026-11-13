import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnResizeMode,
  type ColumnSizingInfoState,
  type SortingState,
} from "@tanstack/react-table";
import { ChevronLeft, ChevronRight, Filter, Loader2, Trash2, UploadCloud } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT, type I18nKey } from "../../i18n";
import { api } from "../../lib/tauri";
import type { TableMeta, FilterCondition, ColumnDef } from "../../types";
import { cx, secondaryButton, statusClass } from "./shared";

type RowData = Record<string, unknown>;

function getOperatorsForType(type: string) {
  switch (type) {
    case "数字":
    case "整数":
      return [
        { label: "database.op_equals", value: "=" },
        { label: "database.op_not_equals", value: "!=" },
        { label: "database.op_gt", value: ">" },
        { label: "database.op_lt", value: "<" },
        { label: "database.op_gte", value: ">=" },
        { label: "database.op_lte", value: "<=" },
      ];
    case "日期":
      return [
        { label: "database.op_equals", value: "=" },
        { label: "database.op_gte", value: ">=" },
        { label: "database.op_lte", value: "<=" },
      ];
    case "布尔":
      return [
        { label: "database.op_equals", value: "=" },
      ];
    case "文本":
    case "单选":
    default:
      return [
        { label: "database.op_equals", value: "=" },
        { label: "database.op_contains", value: "like" },
      ];
  }
}

function CellInput({
  initialValue,
  column,
  onCommit,
  onCancel,
}: {
  initialValue: string;
  column: ColumnDef;
  onCommit: (val: string) => void;
  onCancel: () => void;
}) {
  const [val, setVal] = useState(initialValue);
  const isComposingRef = useRef(false);
  const t = useT();

  if (column.type === "布尔") {
    const isTrue = val === "true" || val === "1" || val === "真" || val === "yes";
    const selectVal = isTrue ? "true" : "false";
    return (
      <select
        autoFocus
        value={selectVal}
        onChange={(e) => {
          onCommit(e.target.value);
        }}
        onBlur={() => {
          onCommit(selectVal);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
        }}
        onClick={(e) => e.stopPropagation()}
        className="w-full bg-surface border border-outline rounded text-sm px-1 py-0.5 text-on-surface focus:border-primary outline-none"
      >
        <option value="true">{t("database.bool_true")}</option>
        <option value="false">{t("database.bool_false")}</option>
      </select>
    );
  }

  if (column.type === "单选" && column.options && column.options.length > 0) {
    return (
      <select
        autoFocus
        value={val}
        onChange={(e) => onCommit(e.target.value)}
        onBlur={() => onCommit(val)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
        }}
        onClick={(e) => e.stopPropagation()}
        className="w-full bg-surface border border-outline rounded text-sm px-1 py-0.5 text-on-surface focus:border-primary outline-none"
      >
        <option value="">{t("database.empty_option")}</option>
        {column.options.map((opt) => (
          <option key={opt} value={opt}>
            {opt}
          </option>
        ))}
      </select>
    );
  }

  if (column.type === "日期") {
    return (
      <input
        autoFocus
        type="date"
        value={val}
        onChange={(e) => setVal(e.target.value)}
        onBlur={() => onCommit(val)}
        onKeyDown={(e) => {
          if (e.key === "Enter") onCommit(val);
          if (e.key === "Escape") onCancel();
        }}
        onClick={(e) => e.stopPropagation()}
        className="w-full bg-transparent outline-none text-on-surface text-sm px-0"
      />
    );
  }

  if (column.type === "数字" || column.type === "整数") {
    const step = column.type === "整数" ? "1" : "any";
    return (
      <input
        autoFocus
        type="number"
        step={step}
        value={val}
        onChange={(e) => setVal(e.target.value)}
        onBlur={() => onCommit(val)}
        onKeyDown={(e) => {
          if (e.key === "Enter") onCommit(val);
          if (e.key === "Escape") onCancel();
        }}
        onClick={(e) => e.stopPropagation()}
        className="w-full bg-transparent outline-none text-on-surface text-sm px-0"
      />
    );
  }

  return (
    <input
      autoFocus
      value={val}
      onChange={(e) => setVal(e.target.value)}
      onCompositionStart={() => {
        isComposingRef.current = true;
      }}
      onCompositionEnd={() => {
        isComposingRef.current = false;
      }}
      onBlur={() => onCommit(val)}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          if (!isComposingRef.current) {
            onCommit(val);
          }
        }
        if (e.key === "Escape") onCancel();
      }}
      onClick={(e) => e.stopPropagation()}
      className="w-full bg-transparent outline-none text-on-surface text-sm px-0"
    />
  );
}

export function TableEditor({
  dbId,
  table,
  selectedRows,
  setSelectedRows,
  onImport,
  onDeleteRows,
  onUpdateCell,
}: {
  dbId: string;
  table: TableMeta;
  selectedRows: Set<string>;
  setSelectedRows: (rows: Set<string>) => void;
  onImport: () => void;
  onDeleteRows: () => void;
  onUpdateCell: (rowId: string, col: string, value: unknown) => void;
}) {
  const t = useT();
  const [rows, setRows] = useState<RowData[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [editingCell, setEditingCell] = useState<string | null>(null);
  const [sorting, setSorting] = useState<SortingState>([]);
  const [columnSizing, setColumnSizing] = useState<Record<string, number>>({});
  const [columnSizingInfo, setColumnSizingInfo] = useState<ColumnSizingInfoState>({
    startOffset: 0,
    startSize: 0,
    deltaOffset: 0,
    deltaPercentage: 0,
    isResizingColumn: false,
    columnSizingStart: [],
  });
  const [showFilterPanel, setShowFilterPanel] = useState(false);
  const [filters, setFilters] = useState<FilterCondition[]>([]);
  const tableWrapRef = useRef<HTMLDivElement>(null);
  const pageSize = 50;

  const loadRows = useCallback(async () => {
    if (!dbId || !table.name) return;
    setLoading(true);
    try {
      const sortCol = sorting[0];
      const activeFilters = filters.filter(
        (f) => f.column && f.operator && f.value !== undefined && f.value !== ""
      );
      const result = await api.listRows(dbId, table.name, {
        page,
        pageSize,
        sortColumn: sortCol?.id,
        sortDirection: sortCol?.desc ? "desc" : "asc",
        filters: activeFilters,
      });
      setRows(result.rows);
      setTotal(result.total);
    } catch (e) {
      console.error(t("database.load_rows_failed"), e);
    } finally {
      setLoading(false);
    }
  }, [dbId, table.name, page, sorting, filters]);

  useEffect(() => {
    loadRows();
  }, [loadRows]);

  function toggleRow(rowId: string) {
    const next = new Set(selectedRows);
    if (next.has(rowId)) next.delete(rowId);
    else next.add(rowId);
    setSelectedRows(next);
  }

  function toggleAll() {
    if (selectedRows.size === rows.length && rows.length > 0) {
      setSelectedRows(new Set());
    } else {
      setSelectedRows(new Set(rows.map((r) => String(r._rowid ?? ""))));
    }
  }

  function startEdit(cellKey: string, _val?: unknown) {
    setEditingCell(cellKey);
  }

  function cancelEdit() {
    setEditingCell(null);
  }

  async function commitEdit(rowId: string, col: string, newVal: string) {
    if (!editingCell) return;
    if (String(editingCell).endsWith(`-${col}`)) {
      await onUpdateCell(rowId, col, newVal);
      loadRows();
    }
    setEditingCell(null);
  }

  function addFilter() {
    if (table.columns.length === 0) return;
    const firstCol = table.columns[0];
    const defaultOp = "=";
    const defaultVal = firstCol.type === "布尔" ? "true" : "";
    setFilters([...filters, { column: firstCol.name, operator: defaultOp, value: defaultVal }]);
  }

  function updateFilter(index: number, key: keyof FilterCondition, val: string) {
    const next = [...filters];
    next[index] = { ...next[index], [key]: val };
    if (key === "column") {
      const colDef = table.columns.find((c) => c.name === val);
      if (colDef) {
        const ops = getOperatorsForType(colDef.type);
        next[index].operator = ops[0].value;
        next[index].value = colDef.type === "布尔" ? "true" : "";
      }
    }
    setFilters(next);
  }

  function removeFilter(index: number) {
    setFilters(filters.filter((_, i) => i !== index));
  }

  function clearFilters() {
    setFilters([]);
  }

  const allSelected = selectedRows.size === rows.length && rows.length > 0;
  const columnHelper = createColumnHelper<RowData>();

  const columns = useMemo(() => {
    return [
      columnHelper.display({
        id: "_select",
        header: () => (
          <button type="button" onClick={toggleAll} className="text-on-surface-variant/70">
            {allSelected ? "☑" : "☐"}
          </button>
        ),
        cell: ({ row }) => {
          const rowId = String(row.original._rowid ?? "");
          return (
            <button
              type="button"
              onClick={(e) => { e.stopPropagation(); toggleRow(rowId); }}
              className="text-on-surface-variant/70"
            >
              {selectedRows.has(rowId) ? "☑" : "☐"}
            </button>
          );
        },
        size: 44,
        minSize: 36,
        maxSize: 80,
        enableSorting: false,
        enableResizing: false,
      }),
      ...table.columns.map((col) =>
        columnHelper.accessor(col.name, {
          id: col.name,
          header: ({ column }) => (
            <div className="flex items-center gap-1 select-none">
              <div className="flex-1 min-w-0">
                <div className="truncate font-semibold">{col.name}</div>
                {col.comment && <div className="mt-0.5 text-[10px] font-normal text-on-surface-variant/40 truncate">{col.comment}</div>}
                {!col.comment && <div className="mt-0.5 text-[10px] font-normal text-on-surface-variant/40 truncate">{col.type}</div>}
              </div>
              {column.getIsSorted() === "asc" && <span className="text-primary text-[10px]">▲</span>}
              {column.getIsSorted() === "desc" && <span className="text-primary text-[10px]">▼</span>}
            </div>
          ),
          cell: ({ getValue, row }) => {
            const rowId = String(row.original._rowid ?? "");
            const cellKey = `${rowId}-${col.name}`;
            const isEditing = editingCell === cellKey;
            const rawVal = getValue();
            const displayVal = String(rawVal ?? "");

            if (isEditing) {
              return (
                <CellInput
                  initialValue={displayVal}
                  column={col}
                  onCommit={(newVal) => commitEdit(rowId, col.name, newVal)}
                  onCancel={cancelEdit}
                />
              );
            }
            if (col.type === "布尔") {
              const isTrue = rawVal === true || rawVal === 1 || String(rawVal).toLowerCase() === "true" || String(rawVal) === "1";
              const isFalse = rawVal === false || rawVal === 0 || String(rawVal).toLowerCase() === "false" || String(rawVal) === "0";
              if (isTrue) return <span className="text-primary font-medium">{t("database.bool_true")}</span>;
              if (isFalse) return <span className="text-on-surface-variant/50">{t("database.bool_false")}</span>;
              return <span className="text-on-surface-variant/30">-</span>;
            }
            if (col.type === "单选") {
              return (
                <span className={cx("rounded-full px-2 py-1 text-xs font-medium", statusClass(rawVal))}>
                  {displayVal}
                </span>
              );
            }
            return <span className="line-clamp-1">{displayVal}</span>;
          },
          enableSorting: true,
          enableResizing: true,
          size: 180,
          minSize: 80,
        }),
      ),
    ];
  }, [table.columns, selectedRows, rows.length, allSelected, editingCell, t]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  const tanstackTable = useReactTable({
    data: rows,
    columns,
    state: {
      sorting,
      pagination: { pageIndex: page - 1, pageSize },
      columnSizing,
      columnSizingInfo,
    },
    onSortingChange: setSorting,
    onColumnSizingChange: setColumnSizing,
    onColumnSizingInfoChange: setColumnSizingInfo,
    enableColumnResizing: true,
    columnResizeMode: "onChange" as ColumnResizeMode,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    manualPagination: true,
    manualSorting: true,
    pageCount: totalPages,
  });

  return (
    <div className="w-full flex flex-col">
      <div className="flex items-center justify-between gap-3 border-b border-outline-variant/20 bg-surface-container-lowest px-4 py-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowFilterPanel(!showFilterPanel)}
            className={secondaryButton(showFilterPanel)}
          >
            <Filter size={14} className="inline mr-2" />{t("database.filter")}
          </button>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={onImport} className={secondaryButton()}>
            <UploadCloud size={14} className="inline mr-2" />{t("database.import_csv")}
          </button>
          {selectedRows.size > 0 && (
            <button type="button" onClick={onDeleteRows} className="h-10 rounded-lg border border-error/30 px-3 text-sm font-medium text-error hover:bg-error/10">
              <Trash2 size={14} className="inline mr-2" />{t("database.delete_selected", { count: selectedRows.size })}
            </button>
          )}
        </div>
      </div>

      {showFilterPanel && (
        <div className="border-b border-outline-variant/20 bg-surface-container-low px-4 py-3 flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-on-surface-variant/70">{t("database.filter_title")}</span>
            <button
              type="button"
              onClick={clearFilters}
              className="text-xs text-error font-medium hover:underline"
            >
              {t("database.clear_filters")}
            </button>
          </div>
          {filters.length === 0 ? (
            <div className="text-xs text-on-surface-variant/40 py-2">{t("database.no_filters")}</div>
          ) : (
            <div className="flex flex-col gap-2">
              {filters.map((f, i) => {
                const colDef = table.columns.find((c) => c.name === f.column);
                const ops = colDef ? getOperatorsForType(colDef.type) : [];
                return (
                  <div key={i} className="flex items-center gap-2 text-xs">
                    <select
                      value={f.column}
                      onChange={(e) => updateFilter(i, "column", e.target.value)}
                      className="rounded border border-outline bg-surface px-2 py-1 text-on-surface outline-none focus:border-primary"
                    >
                      {table.columns.map((c) => (
                        <option key={c.name} value={c.name}>
                          {c.name}
                        </option>
                      ))}
                    </select>

                    <select
                      value={f.operator}
                      onChange={(e) => updateFilter(i, "operator", e.target.value)}
                      className="rounded border border-outline bg-surface px-2 py-1 text-on-surface outline-none focus:border-primary"
                    >
                      {ops.map((op) => (
                        <option key={op.value} value={op.value}>
                          {t(op.label as I18nKey)}
                        </option>
                      ))}
                    </select>

                    {colDef?.type === "布尔" ? (
                      <select
                        value={f.value}
                        onChange={(e) => updateFilter(i, "value", e.target.value)}
                        className="rounded border border-outline bg-surface px-2 py-1 text-on-surface outline-none focus:border-primary"
                      >
                        <option value="true">{t("database.bool_true")}</option>
                        <option value="false">{t("database.bool_false")}</option>
                      </select>
                    ) : colDef?.type === "日期" ? (
                      <input
                        type="date"
                        value={f.value}
                        onChange={(e) => updateFilter(i, "value", e.target.value)}
                        className="rounded border border-outline bg-surface px-2 py-1 text-on-surface outline-none focus:border-primary"
                      />
                    ) : colDef?.type === "数字" || colDef?.type === "整数" ? (
                      <input
                        type="number"
                        value={f.value}
                        onChange={(e) => updateFilter(i, "value", e.target.value)}
                        placeholder={t("database.enter_number")}
                        className="rounded border border-outline bg-surface px-2 py-1 text-on-surface outline-none focus:border-primary w-28"
                      />
                    ) : (
                      <input
                        type="text"
                        value={f.value}
                        onChange={(e) => updateFilter(i, "value", e.target.value)}
                        placeholder={t("database.enter_search_value")}
                        className="rounded border border-outline bg-surface px-2 py-1 text-on-surface outline-none focus:border-primary w-40"
                      />
                    )}

                    <button
                      type="button"
                      onClick={() => removeFilter(i)}
                      className="rounded p-1 text-on-surface-variant/60 hover:bg-surface-container hover:text-error"
                      title={t("database.delete_condition")}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
          <div className="mt-1">
            <button
              type="button"
              onClick={addFilter}
              className="inline-flex items-center gap-1 text-xs text-primary font-medium hover:underline"
            >
              {t("database.add_filter_condition")}
            </button>
          </div>
        </div>
      )}

      <div ref={tableWrapRef} className="w-full overflow-x-auto p-4">
        {loading && rows.length === 0 ? (
          <div className="flex items-center justify-center h-32 text-on-surface-variant/45">
            <Loader2 size={20} className="animate-spin mr-2" /> {t("database.loading_rows")}
          </div>
        ) : (
          <div className={cx("rounded-lg border border-outline-variant/40 bg-surface-container-lowest shadow-sm transition-opacity", loading && "opacity-60")}>
            <table
              className="border-collapse text-sm"
              style={{ width: tanstackTable.getTotalSize() }}
            >
              <thead className="sticky top-0 z-10 bg-surface-container-low">
                {tanstackTable.getHeaderGroups().map((headerGroup) => (
                  <tr key={headerGroup.id}>
                    {headerGroup.headers.map((header) => {
                      const canResize = header.column.getCanResize();
                      const isResizing = header.column.getIsResizing();
                      return (
                        <th
                          key={header.id}
                          style={{ width: header.getSize(), minWidth: header.column.columnDef.minSize }}
                          className={cx(
                            "relative border-b border-r border-outline-variant/25 px-3 py-3 text-left text-xs font-semibold text-on-surface-variant/80 last:border-r-0",
                            header.column.getCanSort() && "cursor-pointer hover:text-on-surface hover:bg-surface-container/50",
                            isResizing && "bg-primary/5",
                          )}
                          onClick={header.column.getToggleSortingHandler()}
                        >
                          {flexRender(header.column.columnDef.header, header.getContext())}
                            {canResize && (
                            <div
                              onMouseDown={header.getResizeHandler()}
                              onTouchStart={header.getResizeHandler()}
                              onClick={(e) => e.stopPropagation()}
                              className={cx(
                                "absolute right-0 top-0 h-full w-2 cursor-col-resize touch-none transition-colors z-10",
                                isResizing ? "bg-primary" : "bg-transparent hover:bg-primary/40",
                              )}
                            />
                          )}
                        </th>
                      );
                    })}
                  </tr>
                ))}
              </thead>
              <tbody>
                {tanstackTable.getRowModel().rows.map((row, rowIndex) => (
                  <tr key={row.id} className={cx("group", rowIndex % 2 === 0 ? "bg-surface" : "bg-surface-container-lowest")}>
                    {row.getVisibleCells().map((cell, cellIndex) => {
                      const rowId = String(row.original._rowid ?? "");
                      const cellKey = `${rowId}-${cell.column.id}`;
                      const isEditing = editingCell === cellKey;
                      const isFirstCol = cellIndex === 0;
                      return (
                        <td
                          key={cell.id}
                          style={{ width: cell.column.getSize() }}
                          className={cx(
                            "border-b border-r border-outline-variant/20 px-3 py-2.5 text-on-surface last:border-r-0",
                            isEditing && "outline outline-2 -outline-offset-2 outline-primary/70 bg-primary/5",
                            !isFirstCol && "cursor-text hover:bg-primary/5 hover:text-on-surface",
                            isFirstCol && "hover:bg-surface-container-low",
                          )}
                          onClick={() => {
                            if (cell.column.id === "_select" || isEditing) return;
                            startEdit(cellKey, cell.getValue());
                          }}
                        >
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </td>
                      );
                    })}
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={table.columns.length + 1} className="py-12 text-center text-on-surface-variant/40 text-sm border-b border-outline-variant/20">
                      {t("database.empty_table")}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="flex h-11 items-center justify-between border-t border-outline-variant/20 px-4 text-xs text-on-surface-variant/55">
        <span>{t("database.rows_summary", { total: total.toLocaleString(), selected: selectedRows.size })}</span>
        <span className="flex items-center gap-2">
          {t("database.per_page", { count: pageSize })}
          <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} className="disabled:opacity-30">
            <ChevronLeft size={13} />
          </button>
          {t("database.page_of", { page, total: totalPages })}
          <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages} className="disabled:opacity-30">
            <ChevronRight size={13} />
          </button>
        </span>
      </div>
    </div>
  );
}
