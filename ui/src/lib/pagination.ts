/** 列表分页：默认每页 50 条，页码越界时自动收敛到合法范围。 */
export const DEFAULT_PAGE_SIZE = 50;

/** 可选的每页条数档位。 */
export const PAGE_SIZE_OPTIONS = [50, 100, 200] as const;

export interface PaginationSlice<T> {
  items: T[];
  /** 实际生效的页码（1 基，已按总数收敛）。 */
  page: number;
  pageCount: number;
  total: number;
  /** 当前页首条序号（1 基）；空列表为 0。 */
  start: number;
  /** 当前页末条序号（1 基）；空列表为 0。 */
  end: number;
}

export function paginate<T>(
  items: readonly T[],
  page: number,
  pageSize: number = DEFAULT_PAGE_SIZE,
): PaginationSlice<T> {
  const size = Math.max(1, Math.floor(pageSize) || DEFAULT_PAGE_SIZE);
  const total = items.length;
  const pageCount = Math.max(1, Math.ceil(total / size));
  const requested = Math.floor(page) || 1;
  const safePage = Math.min(Math.max(1, requested), pageCount);
  const offset = (safePage - 1) * size;
  const slice = items.slice(offset, offset + size);
  return {
    items: slice,
    page: safePage,
    pageCount,
    total,
    start: total === 0 ? 0 : offset + 1,
    end: offset + slice.length,
  };
}
