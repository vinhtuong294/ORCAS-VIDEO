import React, { useMemo } from "react";
import { useAppContext } from "../../context/AppContext";
import { formatDayOnly } from "../../utils/formatters";
import { UI_COLORS } from "../../utils/semanticColors";
import { useTableView } from "../../hooks/useTableView";
import {
  DAILY_DETAIL_MOBILE_STICKY_WIDTH,
  DAILY_DETAIL_STICKY_WIDTH,
  dailyGridClassName,
  dailyGridStyle,
  dailySummaryMobileStickyWidth,
  dailySummaryStickyWidth,
} from "../../utils/dailyGridLayout";
import { SortableHeader, TablePagination } from "../shared/TableControls";
import StatusCell from "../shared/StatusCell";

export default function OrdersTab() {
  const { dbStatus, activeCreators, filteredDates, groupedFilteredDates, viewMode } = useAppContext();

  if (!dbStatus) return <p className="text-muted">Loading...</p>;

  if (viewMode === "total") return <TotalView />;
  return <DetailView />;
}

function DetailView() {
  const { dbStatus, activeCreators, filteredDates, groupedFilteredDates, sortedShops } = useAppContext();

  const shopStatusMap = {};
  sortedShops.forEach((s) => { shopStatusMap[s.shop_name] = s.status || "active"; });
  const shopColor = (name) => {
    const st = shopStatusMap[name] || "active";
    return st === "die" ? "#ef4444" : st === "pending" ? "#fb923c" : undefined;
  };
  const sortAccessors = useMemo(
    () => Object.fromEntries(filteredDates.map((d) => [
      d,
      (creator) => {
        const cell = dbStatus.matrix?.ALL?.[creator]?.[d];
        return cell?.imported ? (cell?.orders ?? 0) : null;
      },
    ])),
    [dbStatus, filteredDates]
  );
  const table = useTableView(activeCreators, {
    defaultPageSize: 25,
    sortAccessors,
    resetKey: `orders-detail-${filteredDates.join("|")}-${activeCreators.length}`,
  });

  return (
    <div className="table-scroll-container">
      <table
        className={dailyGridClassName()}
        style={dailyGridStyle(
          DAILY_DETAIL_STICKY_WIDTH,
          filteredDates.length,
          DAILY_DETAIL_MOBILE_STICKY_WIDTH
        )}
      >
        <colgroup>
          <col className="daily-col-seller" />
          <col className="daily-col-shop" />
          <col className="daily-col-account" />
          {filteredDates.map((d) => (
            <col key={d} className="daily-col-day" />
          ))}
        </colgroup>
        <thead>
          <tr>
            <th className="sticky-header sticky-col-0">Seller</th>
            <th className="sticky-header sticky-col-1">Shop</th>
            <th className="sticky-header sticky-col-2">Account</th>
            {Object.entries(groupedFilteredDates).map(([month, days]) => (
              <th key={month} colSpan={days.length} className="month-header">{month}</th>
            ))}
          </tr>
          <tr>
            <th className="sticky-header-sub sticky-col-0" />
            <th className="sticky-header-sub sticky-col-1" />
            <th className="sticky-header-sub sticky-col-2" />
            {filteredDates.map((d) => (
              <SortableHeader
                key={d}
                sortKey={d}
                sortState={table.sortState}
                onSort={table.toggleSort}
                className="day-header"
                align="center"
              >
                {formatDayOnly(d)}
              </SortableHeader>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.pageRows.map((c) => {
            const info = dbStatus.creators_info?.[c];
            const color = shopColor(info?.shop);
            return (
              <tr key={c} className="grid-row">
                <td className="sticky-cell sticky-col-0">{info?.seller || "N/A"}</td>
                <td className="sticky-cell sticky-col-1" style={color ? { color } : {}}>{info?.shop || "N/A"}</td>
                <td className="sticky-cell sticky-col-2">{info?.creator_name || c}</td>
                {filteredDates.map((d) => {
                  const cell = dbStatus.matrix?.ALL?.[c]?.[d];
                  const imported = cell?.imported || false;
                  const value = cell?.orders || 0;
                  return (
                    <td key={d} className="grid-cell">
                      <StatusCell value={value} imported={imported} type="orders" />
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
      <TablePagination
        page={table.page}
        pageSize={table.pageSize}
        pageSizeOptions={table.pageSizeOptions}
        pageStart={table.pageStart}
        pageEnd={table.pageEnd}
        totalRows={table.totalRows}
        totalPages={table.totalPages}
        onPageChange={table.setPage}
        onPageSizeChange={table.setPageSize}
      />
    </div>
  );
}

function TotalView() {
  const { dbStatus, activeCreators, filteredDates, groupedFilteredDates } = useAppContext();

  const sellerMap = {};
  const shopMap = {};

  activeCreators.forEach((c) => {
    const info = dbStatus.creators_info?.[c];
    const sName = info?.seller || "N/A";
    const shName = info?.shop || "N/A";
    const keyShop = `${sName}_${shName}`;

    if (!sellerMap[sName]) sellerMap[sName] = { seller: sName, dailyData: {}, importedDays: {} };
    if (!shopMap[keyShop]) shopMap[keyShop] = { seller: sName, shop: shName, dailyData: {}, importedDays: {} };

    filteredDates.forEach((d) => {
      const cell = dbStatus.matrix?.ALL?.[c]?.[d];
      const imported = cell?.imported || false;
      const val = imported ? (cell?.orders ?? 0) : 0;
      if (imported) {
        sellerMap[sName].importedDays[d] = true;
        shopMap[keyShop].importedDays[d] = true;
      }
      sellerMap[sName].dailyData[d] = (sellerMap[sName].dailyData[d] || 0) + val;
      shopMap[keyShop].dailyData[d] = (shopMap[keyShop].dailyData[d] || 0) + val;
    });
  });

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "40px" }}>
      <SummaryTable
        title="TOTAL BY SELLER (ORDERS)"
        titleBg="#1e293b"
        rows={Object.values(sellerMap).sort((a, b) => a.seller.localeCompare(b.seller))}
        columns={[{ key: "seller", label: "Seller" }]}
        filteredDates={filteredDates}
        groupedFilteredDates={groupedFilteredDates}
        color={UI_COLORS.primary}
      />
      <SummaryTable
        title="TOTAL BY SHOP (ORDERS)"
        titleBg="#334155"
        rows={Object.values(shopMap).sort((a, b) => a.seller.localeCompare(b.seller))}
        columns={[{ key: "seller", label: "Seller" }, { key: "shop", label: "Shop" }]}
        filteredDates={filteredDates}
        groupedFilteredDates={groupedFilteredDates}
        color={UI_COLORS.primary}
      />
    </div>
  );
}

function SummaryTable({ title, titleBg, rows, columns, filteredDates, groupedFilteredDates, color }) {
  const stickyWidth = dailySummaryStickyWidth(columns);
  const mobileStickyWidth = dailySummaryMobileStickyWidth(columns);
  const sortAccessors = useMemo(
    () => Object.fromEntries(filteredDates.map((d) => [
      d,
      (row) => (row.importedDays?.[d] ? (row.dailyData[d] || 0) : null),
    ])),
    [filteredDates]
  );
  const table = useTableView(rows, {
    defaultPageSize: 25,
    sortAccessors,
    resetKey: `${title}-${filteredDates.join("|")}-${rows.length}`,
  });

  return (
    <div className="table-scroll-container">
      <div className="grid-title" style={{ background: titleBg }}>{title}</div>
      <table
        className={dailyGridClassName()}
        style={dailyGridStyle(stickyWidth, filteredDates.length, mobileStickyWidth)}
      >
        <colgroup>
          {columns.map((col) => (
            <col key={col.key} className={col.key === "shop" ? "daily-col-shop" : "daily-col-seller"} />
          ))}
          {filteredDates.map((d) => (
            <col key={d} className="daily-col-day" />
          ))}
        </colgroup>
        <thead>
          <tr>
            {columns.map((col, i) => (
              <th key={col.key} className={`sticky-header sticky-col-${i}`}>{col.label}</th>
            ))}
            {Object.entries(groupedFilteredDates).map(([month, days]) => (
              <th key={month} colSpan={days.length} className="month-header">{month}</th>
            ))}
          </tr>
          <tr>
            {columns.map((col, i) => (
              <th key={col.key} className={`sticky-header-sub sticky-col-${i}`} />
            ))}
            {filteredDates.map((d) => (
              <SortableHeader
                key={d}
                sortKey={d}
                sortState={table.sortState}
                onSort={table.toggleSort}
                className="day-header"
                align="center"
              >
                {formatDayOnly(d)}
              </SortableHeader>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.pageRows.map((row, i) => (
            <tr key={i} className="grid-row">
              {columns.map((col, ci) => (
                <td key={col.key} className={`sticky-cell sticky-col-${ci}`}>{row[col.key]}</td>
              ))}
              {filteredDates.map((d) => {
                const imported = row.importedDays?.[d];
                const v = row.dailyData[d] || 0;
                if (!imported) {
                  return <td key={d} className="grid-cell" style={{ color: "#94a3b8" }}>-</td>;
                }
                return (
                  <td key={d} className="grid-cell" style={{ fontWeight: 700, color: v > 0 ? color : "var(--metric-neutral)" }}>
                    {v}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <TablePagination
        page={table.page}
        pageSize={table.pageSize}
        pageSizeOptions={table.pageSizeOptions}
        pageStart={table.pageStart}
        pageEnd={table.pageEnd}
        totalRows={table.totalRows}
        totalPages={table.totalPages}
        onPageChange={table.setPage}
        onPageSizeChange={table.setPageSize}
      />
    </div>
  );
}
