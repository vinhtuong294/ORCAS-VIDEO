import React from "react";
import { useAppContext } from "../../context/AppContext";
import { formatDayOnly } from "../../utils/formatters";

export default function DataGrid({ rows, columns, renderCell, title, titleBg }) {
  const { filteredDates, groupedFilteredDates } = useAppContext();

  return (
    <div className="table-scroll-container">
      {title && (
        <div className="grid-title" style={{ background: titleBg || "#1e293b" }}>
          {title}
        </div>
      )}
      <table className="data-grid">
        <thead>
          <tr>
            {columns.map((col, i) => (
              <th
                key={col.key}
                className={`sticky-header sticky-col-${i}`}
                style={{ minWidth: col.width || "100px" }}
              >
                {col.label}
              </th>
            ))}
            {Object.entries(groupedFilteredDates).map(([month, days]) => (
              <th key={month} colSpan={days.length} className="month-header">
                {month}
              </th>
            ))}
          </tr>
          <tr>
            {columns.map((col, i) => (
              <th key={col.key} className={`sticky-header-sub sticky-col-${i}`} />
            ))}
            {filteredDates.map((d) => (
              <th key={d} className="day-header">{formatDayOnly(d)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIdx) => (
            <tr key={rowIdx} className="grid-row">
              {columns.map((col, i) => (
                <td key={col.key} className={`sticky-cell sticky-col-${i}`}>
                  {row[col.key]}
                </td>
              ))}
              {filteredDates.map((d) => (
                <td key={d} className="grid-cell">
                  {renderCell(row, d)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
