import React from "react";

export function SortableHeader({
  children,
  sortKey,
  sortState,
  onSort,
  className = "th",
  style,
  align = "left",
}) {
  const active = sortState?.key === sortKey;
  const direction = active ? sortState.direction : "";

  return (
    <th className={className} style={style}>
      <button
        type="button"
        className={`sort-header-button ${active ? "active" : ""}`}
        onClick={() => onSort(sortKey)}
        style={{ justifyContent: align === "center" ? "center" : "flex-start" }}
        title={active ? `Sorted ${direction}` : "Sort"}
      >
        <span>{children}</span>
        <span className={`sort-indicator ${active ? "active" : ""} ${direction || "none"}`} aria-hidden="true">
          <span className="sort-arrow sort-arrow-up" />
          <span className="sort-arrow sort-arrow-down" />
        </span>
      </button>
    </th>
  );
}

export function TablePagination({
  page,
  pageSize,
  pageSizeOptions,
  pageStart,
  pageEnd,
  totalRows,
  totalPages,
  onPageChange,
  onPageSizeChange,
}) {
  if (!totalRows) return null;

  return (
    <div className="table-pagination">
      <div className="table-pagination-summary">
        {pageStart}-{pageEnd} / {totalRows}
      </div>
      <div className="table-pagination-controls">
        <label className="table-page-size-label">
          Rows/page
          <select
            value={pageSize}
            onChange={(event) => onPageSizeChange(event.target.value)}
            className="select table-page-size"
          >
            {pageSizeOptions.map((option) => (
              <option key={option} value={option}>{option}</option>
            ))}
          </select>
        </label>
        <button
          type="button"
          className="pagination-button"
          onClick={() => onPageChange(1)}
          disabled={page <= 1}
        >
          &lt;&lt;
        </button>
        <button
          type="button"
          className="pagination-button"
          onClick={() => onPageChange(page - 1)}
          disabled={page <= 1}
        >
          &lt;
        </button>
        <span className="table-page-current">
          {page} / {totalPages}
        </span>
        <button
          type="button"
          className="pagination-button"
          onClick={() => onPageChange(page + 1)}
          disabled={page >= totalPages}
        >
          &gt;
        </button>
        <button
          type="button"
          className="pagination-button"
          onClick={() => onPageChange(totalPages)}
          disabled={page >= totalPages}
        >
          &gt;&gt;
        </button>
      </div>
    </div>
  );
}
