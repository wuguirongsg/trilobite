import { describe, expect, it } from "vitest";
import {
  SQL_QUERY_SNAPSHOT_ROW_LIMIT,
  buildSqlQuerySnapshot,
  parseSqlQueryFenceContent,
  serializeSqlQueryMarkdown,
  snapshotToGfmTable,
  sqlQueryFenceToExportMarkdown,
} from "./SqlQueryBlock";

describe("SqlQueryBlock helpers", () => {
  it("builds truncated snapshots", () => {
    const rows = Array.from({ length: SQL_QUERY_SNAPSHOT_ROW_LIMIT + 5 }, (_, i) => [
      `r${i}`,
      i,
    ]);
    const snapshot = buildSqlQuerySnapshot({
      columns: ["name", "n"],
      rows,
      rowCount: rows.length,
      elapsedMs: 3,
    });
    expect(snapshot.rows).toHaveLength(SQL_QUERY_SNAPSHOT_ROW_LIMIT);
    expect(snapshot.truncated).toBe(true);
    expect(snapshot.rowCount).toBe(SQL_QUERY_SNAPSHOT_ROW_LIMIT + 5);
  });

  it("round-trips fence JSON", () => {
    const snapshot = {
      columns: ["title", "year"],
      rows: [["Foo", "2024"]],
      rowCount: 1,
      truncated: false,
      capturedAt: "2026-07-17T14:30:00.000Z",
      elapsedMs: 12,
    };
    const md = serializeSqlQueryMarkdown({
      dbId: "db-1",
      sql: "SELECT title, year FROM papers",
      snapshot: JSON.stringify(snapshot),
    });
    expect(md).toContain("```sql-query");
    const body = md.replace(/^```sql-query\n/, "").replace(/\n```$/, "");
    const parsed = parseSqlQueryFenceContent(body);
    expect(parsed.dbId).toBe("db-1");
    expect(parsed.sql).toContain("SELECT title");
    expect(parsed.snapshot?.columns).toEqual(["title", "year"]);
    expect(parsed.snapshot?.rows[0]).toEqual(["Foo", "2024"]);
  });

  it("exports snapshot as GFM table", () => {
    const gfm = snapshotToGfmTable({
      columns: ["a", "b"],
      rows: [["1", "x|y"]],
      rowCount: 1,
      truncated: false,
      capturedAt: "",
      elapsedMs: 1,
    });
    expect(gfm).toContain("| a | b |");
    expect(gfm).toContain("| --- | --- |");
    expect(gfm).toContain("| 1 | x\\|y |");
  });

  it("falls back to sql fence when exporting without snapshot", () => {
    const out = sqlQueryFenceToExportMarkdown(
      JSON.stringify({ dbId: "x", sql: "SELECT 1" }),
    );
    expect(out).toContain("```sql");
    expect(out).toContain("SELECT 1");
  });
});
