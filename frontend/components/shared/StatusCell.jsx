import React from "react";

export default function StatusCell({ value, imported, type }) {
  if (!imported) {
    return <span className="cell-no-import">-</span>;
  }
  if (value === 0 || value === null || value === undefined) {
    return <span className="cell-zero">0</span>;
  }
  const className = type === "orders" ? "cell-positive-orders" : "cell-positive";
  return <span className={className}>{value}</span>;
}
