import React from "react";
import { useAppContext } from "../../context/AppContext";
import { formatDayOnly } from "../../utils/formatters";
import { useTableView } from "../../hooks/useTableView";
import { getReportingTodayDate } from "../../utils/datePeriods";
import { apiFetch } from "../../hooks/useApi";
import UploadCard from "../UploadCard";
import MultiSelectDropdown from "../shared/MultiSelectDropdown";
import PeriodFilter from "../shared/PeriodFilter";
import { TablePagination } from "../shared/TableControls";

const STATUS_DOT = {
  pending: { color: "#fb923c", label: "⚠" },
  die:     { color: "#ef4444", label: "✕" },
};

const STATUS_ROW_BG = {
  pending: "rgba(251,146,60,0.06)",
  die:     "rgba(239,68,68,0.06)",
};

function dateInRange(dateStr, rangeStr) {
  if (!rangeStr) return false;
  const match = rangeStr.match(/(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})/);
  if (!match) return false;
  return dateStr >= match[1] && dateStr <= match[2];
}

function getDateState(dateStr, cell) {
  if (!cell?.imported) return "";
  if (!cell.range) return "Y";
  return dateInRange(dateStr, cell.range) ? "Y" : "X";
}

function mergeDateState(currentState, nextState) {
  if (!nextState) return currentState;
  if (nextState === "X") return "X";
  return currentState || nextState;
}

export default function DatabaseTab() {
  const {
    dbStatus, sortedShops, loadInitialData,
    authUser,
    availableMonths, dashboardUserFilter, setDashboardUserFilter,
    dbDateFilter, setDbDateFilter, dbCustomRange, setDbCustomRange, dbFilteredDates, dbGroupedFilteredDates,
  } = useAppContext();
  const isAdmin = authUser?.role === "admin";
  const sellerOptions = isAdmin
    ? [...new Set(sortedShops.map((shop) => shop.user_name).filter(Boolean))].sort()
    : [authUser?.seller_name].filter(Boolean);
  const reportingToday = getReportingTodayDate();

  // Use sortedShops as base — all shops always appear (fix for TF161 display bug)
  const shopGroups = {};
  if (dbStatus) {
    sortedShops.forEach((s) => {
      if (dashboardUserFilter.length > 0 && !dashboardUserFilter.includes(s.user_name)) return;
      shopGroups[s.shop_name] = {
        seller: s.user_name,
        shop: s.shop_name,
        status: s.status || "active",
        dailyRanges: {},
      };
    });
  }

  const detailedMatrix = dbStatus?.matrix?.ALL;
  const shopMatrix = dbStatus?.shop_matrix?.ALL;
  const statusMatrix = detailedMatrix || shopMatrix || {};
  const statusRows = detailedMatrix
    ? (dbStatus?.status_rows || Object.keys(detailedMatrix))
    : (dbStatus?.shop_status_rows || dbStatus?.status_rows || dbStatus?.creators || Object.keys(statusMatrix));
  const statusInfo = detailedMatrix
    ? (dbStatus?.creators_info || {})
    : (dbStatus?.shop_status_info || dbStatus?.creators_info || {});

  // Same display style as b5f1dad: rows come from shops, then upload data is filled by shop.
  statusRows.forEach((rowKey) => {
    const info = statusInfo[rowKey] || {};
    const shName = info?.shop;
    if (!shName || !shopGroups[shName]) return;

    dbFilteredDates.forEach((d) => {
      const nextState = getDateState(d, statusMatrix[rowKey]?.[d]);
      shopGroups[shName].dailyRanges[d] = mergeDateState(shopGroups[shName].dailyRanges[d], nextState);
    });
  });
  const databaseRows = Object.values(shopGroups).sort((a, b) => a.seller.localeCompare(b.seller));
  const table = useTableView(databaseRows, {
    defaultPageSize: 25,
    resetKey: `database-${dashboardUserFilter.join("|")}-${dbFilteredDates.join("|")}-${databaseRows.length}`,
  });

  if (!dbStatus) return <p className="text-muted">Loading...</p>;

  const handleDeleteShopDay = async (shopName, date) => {
    if (window.confirm(`Delete all data for shop [${shopName}] on [${date}]?`)) {
      await apiFetch(`/shops/delete-day?shop_name=${encodeURIComponent(shopName)}&report_date=${date}`, { method: "DELETE" });
      await loadInitialData();
    }
  };

  return (
    <>
    <UploadCard />
    <div className="card mb-20 sticky-filter-card database-filter-card">
      <div className="flex gap-20 items-end flex-wrap">
        <PeriodFilter
          value={dbDateFilter}
          onChange={setDbDateFilter}
          dates={dbStatus?.dates || []}
          availableMonths={availableMonths}
          customStartDate={dbCustomRange.startDate}
          customEndDate={dbCustomRange.endDate}
          onCustomStartDateChange={(startDate) => setDbCustomRange((prev) => ({ ...prev, startDate }))}
          onCustomEndDateChange={(endDate) => setDbCustomRange((prev) => ({ ...prev, endDate }))}
          includeCurrentUSWeek
          minWidth={260}
          style={{ flex: "0 0 280px" }}
        />
        {isAdmin && (
          <MultiSelectDropdown
            label="Filter Sellers"
            options={sellerOptions}
            value={dashboardUserFilter}
            onChange={setDashboardUserFilter}
            placeholder="All sellers"
            minWidth={220}
            style={{ flex: "0 0 220px" }}
          />
        )}
      </div>
    </div>
    <div className="table-scroll-container">
      <div className="grid-title" style={{ background: "#1e293b" }}>
        DATABASE STATUS (GROUPED BY SHOP)
      </div>
      <table className="data-grid">
        <thead>
          <tr>
            <th className="sticky-header sticky-col-0">Seller</th>
            <th className="sticky-header sticky-col-1" style={{ borderRight: "2px solid #cbd5e1" }}>Shop</th>
            {Object.entries(dbGroupedFilteredDates).map(([month, days]) => (
              <th key={month} colSpan={days.length} className="month-header">{month}</th>
            ))}
          </tr>
          <tr>
            <th className="sticky-header-sub sticky-col-0" />
            <th className="sticky-header-sub sticky-col-1" style={{ borderRight: "2px solid #cbd5e1" }} />
            {dbFilteredDates.map((d) => (
              <th
                key={d}
                className={`day-header${d === reportingToday ? " database-today-header" : ""}`}
                title={d === reportingToday ? `Today (US): ${d}` : d}
              >
                {formatDayOnly(d)}
                {d === reportingToday && <span className="database-today-label">Today</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.pageRows
            .map((row) => {
              const dot = STATUS_DOT[row.status];
              return (
                <tr
                  key={row.shop}
                  className="grid-row"
                  style={STATUS_ROW_BG[row.status] ? { background: STATUS_ROW_BG[row.status] } : {}}
                >
                  <td className="sticky-cell sticky-col-0">{row.seller}</td>
                  <td className="sticky-cell sticky-col-1" style={{ borderRight: "2px solid #cbd5e1" }}>
                    {dot && (
                      <span style={{ color: dot.color, marginRight: 5, fontSize: 11 }}>{dot.label}</span>
                    )}
                    {row.shop}
                  </td>
                  {dbFilteredDates.map((d) => {
                    const state = row.dailyRanges[d];
                    const deletable = isAdmin && (state === "Y" || state === "X");
                    return (
                      <td
                        key={d}
                        className={`grid-cell${d === reportingToday ? " database-today-cell" : ""}`}
                        title={deletable ? "Double-click để xoá data ngày này" : ""}
                        onDoubleClick={() => deletable && handleDeleteShopDay(row.shop, d)}
                        style={{ cursor: deletable ? "pointer" : "default", textAlign: "center" }}
                      >
                        {state === "Y" ? (
                          <span style={{ color: "#22c55e", fontWeight: 700 }}>✓</span>
                        ) : state === "X" ? (
                          <span style={{ color: "#ef4444", fontWeight: 700 }}>✗</span>
                        ) : (
                          <span className="range-empty">-</span>
                        )}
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
    </>
  );
}
