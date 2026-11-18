import { describe, expect, it } from "vitest";
import { DEFAULT_PAGE_SIZE, paginate } from "./pagination";

const range = (n: number) => Array.from({ length: n }, (_, i) => i + 1);

describe("paginate", () => {
  it("默认每页 50 条", () => {
    expect(DEFAULT_PAGE_SIZE).toBe(50);
    const result = paginate(range(200), 1);
    expect(result.items).toHaveLength(50);
    expect(result.items[0]).toBe(1);
    expect(result.items[49]).toBe(50);
    expect(result.pageCount).toBe(4);
    expect(result.total).toBe(200);
    expect(result.start).toBe(1);
    expect(result.end).toBe(50);
  });

  it("切页返回对应区间", () => {
    const result = paginate(range(200), 3);
    expect(result.items[0]).toBe(101);
    expect(result.items[49]).toBe(150);
    expect(result.start).toBe(101);
    expect(result.end).toBe(150);
  });

  it("末页只返回剩余条目", () => {
    const result = paginate(range(120), 3);
    expect(result.items).toHaveLength(20);
    expect(result.start).toBe(101);
    expect(result.end).toBe(120);
  });

  it("页码越界收敛到合法范围", () => {
    expect(paginate(range(120), 99).page).toBe(3);
    expect(paginate(range(120), 0).page).toBe(1);
    expect(paginate(range(120), -5).page).toBe(1);
  });

  it("空列表仍返回第 1 页且区间为 0", () => {
    const result = paginate([], 1);
    expect(result.items).toEqual([]);
    expect(result.pageCount).toBe(1);
    expect(result.total).toBe(0);
    expect(result.start).toBe(0);
    expect(result.end).toBe(0);
  });

  it("尊重自定义每页条数", () => {
    const result = paginate(range(10), 2, 4);
    expect(result.items).toEqual([5, 6, 7, 8]);
    expect(result.pageCount).toBe(3);
  });

  it("每页条数非法时回落默认值", () => {
    const result = paginate(range(60), 1, 0);
    expect(result.items).toHaveLength(50);
  });
});
