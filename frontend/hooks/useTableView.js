import { useEffect, useMemo, useState } from "react";

export const DEFAULT_PAGE_SIZE_OPTIONS = [10, 25, 50, 100];

export function toSortableNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "boolean") return value ? 1 : 0;

  const cleaned = String(value)
    .trim()
    .replace(/,/g, "")
    .replace(/%/g, "")
    .replace(/[^\d.-]/g, "");

  if (!cleaned || cleaned === "-" || cleaned === "." || cleaned === "-.") return null;

  const number = Number(cleaned);
  return Number.isFinite(number) ? number : null;
}

function getValue(row, accessor) {
  if (typeof accessor === "function") return accessor(row);
  if (typeof accessor === "string") return row?.[accessor];
  return null;
}

function compareValues(aValue, bValue, direction) {
  const aNumber = toSortableNumber(aValue);
  const bNumber = toSortableNumber(bValue);
  const aMissing = aNumber === null;
  const bMissing = bNumber === null;
  const multiplier = direction === "asc" ? 1 : -1;

  if (aMissing && bMissing) {
    return String(aValue ?? "").localeCompare(String(bValue ?? "")) * multiplier;
  }
  if (aMissing) return 1;
  if (bMissing) return -1;

  return (aNumber - bNumber) * multiplier;
}

export function useTableView(rows = [], options = {}) {
  const {
    defaultPageSize = 25,
    pageSizeOptions = DEFAULT_PAGE_SIZE_OPTIONS,
    sortAccessors = {},
    sortCycle = "two-state",
    resetKey = "",
  } = options;

  const safeRows = Array.isArray(rows) ? rows : [];
  const [page, setPage] = useState(1);
  const [pageSize, setPageSizeState] = useState(defaultPageSize);
  const [sortState, setSortState] = useState(null);

  const sortedRows = useMemo(() => {
    if (!sortState?.key) return safeRows;

    const accessor = sortAccessors[sortState.key] || sortState.key;
    return safeRows
      .map((row, index) => ({ row, index }))
      .sort((a, b) => {
        const result = compareValues(getValue(a.row, accessor), getValue(b.row, accessor), sortState.direction);
        return result === 0 ? a.index - b.index : result;
      })
      .map((item) => item.row);
  }, [safeRows, sortAccessors, sortState]);

  const totalRows = sortedRows.length;
  const totalPages = Math.max(1, Math.ceil(totalRows / pageSize));
  const currentPage = Math.min(Math.max(page, 1), totalPages);
  const pageRows = useMemo(() => {
    const start = (currentPage - 1) * pageSize;
    return sortedRows.slice(start, start + pageSize);
  }, [currentPage, pageSize, sortedRows]);

  useEffect(() => {
    setPage(1);
  }, [pageSize, resetKey, sortState?.key, sortState?.direction]);

  useEffect(() => {
    setPage((current) => Math.min(Math.max(current, 1), totalPages));
  }, [totalPages]);

  const setPageSize = (nextSize) => {
    const parsed = Number(nextSize);
    if (Number.isFinite(parsed) && parsed > 0) setPageSizeState(parsed);
  };

  const toggleSort = (key) => {
    setSortState((current) => {
      if (current?.key !== key) return { key, direction: "desc" };
      if (current.direction === "desc") return { key, direction: "asc" };
      if (sortCycle === "tri-state") return null;
      return { key, direction: "desc" };
    });
  };

  const pageStart = totalRows === 0 ? 0 : (currentPage - 1) * pageSize + 1;
  const pageEnd = Math.min(currentPage * pageSize, totalRows);

  return {
    page: currentPage,
    pageSize,
    pageSizeOptions,
    pageRows,
    sortedRows,
    totalRows,
    totalPages,
    pageStart,
    pageEnd,
    sortState,
    setPage,
    setPageSize,
    toggleSort,
  };
}
