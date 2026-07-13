import React, { useState, useEffect, useMemo } from "react";
import { apiFetch } from "../../hooks/useApi";
import { useAppContext } from "../../context/AppContext";
import { useTableView } from "../../hooks/useTableView";
import MultiSelectDropdown from "../shared/MultiSelectDropdown";
import SearchableSelect from "../shared/SearchableSelect";
import { TablePagination } from "../shared/TableControls";
import { formatReportingDateTime, formatReportingTime } from "../../utils/datePeriods";

const TYPE_META = {
  account_stagnant:  { label: "Account stagnant", color: "#c9a84b", bg: "rgba(201,168,75,0.10)",  border: "rgba(201,168,75,0.30)" },
  video_crash:       { label: "Video crash",      color: "#d87171", bg: "rgba(216,113,113,0.10)", border: "rgba(216,113,113,0.30)" },
  order_collapse:    { label: "Order collapse",   color: "#d6657a", bg: "rgba(214,101,122,0.10)", border: "rgba(214,101,122,0.30)" },
  order_breakout:    { label: "Order breakout",   color: "#22c55e", bg: "rgba(34,197,94,0.10)",  border: "rgba(34,197,94,0.30)" },
  view_breakout:     { label: "View breakout",    color: "#62b884", bg: "rgba(98,184,132,0.10)",  border: "rgba(98,184,132,0.30)" },
  high_view_no_sold: { label: "High view, no sold", color: "#d39b42", bg: "rgba(211,155,66,0.10)", border: "rgba(211,155,66,0.30)" },
  account_overdue:   { label: "No upload",        color: "#a69ad8", bg: "rgba(166,154,216,0.10)", border: "rgba(166,154,216,0.30)" },
};

const NEGATIVE_TYPE_KEYS = ["account_stagnant", "video_crash", "order_collapse", "high_view_no_sold", "account_overdue"];

const SEVERITY_META = {
  high:   { color: "#ef4444" },
  medium: { color: "#fb923c" },
  low:    { color: "#60a5fa" },
};

const OPPORTUNITY_COLOR = "#22c55e";

const SCOPE_META = {
  video:   { label: "Video", color: "#60a5fa" },
  product: { label: "Product", color: "#f59e0b" },
  account: { label: "Channel", color: "#a78bfa" },
};

const SCOPE_FILTERS = ["video", "product", "account"];

const METRIC_LABELS = {
  span_days: "Days",
  snapshots: "Snapshots",
  recent_new_vv: "Recent new views",
  baseline_daily_vv: "Baseline views/day",
  span: "Range",
  peak_daily_vv: "Peak views/day",
  latest_daily_vv: "Latest views/day",
  drop_pct: "Drop (%)",
  peak_date: "Peak date",
  peak_daily_sold: "Peak sold/day",
  latest_daily_sold: "Latest sold/day",
  latest_daily_orders: "Latest orders/day",
  avg_recent_orders: "Average recent orders/day",
  avg_recent_vv: "Average recent views/day",
  multiplier: "Multiplier",
  window_vv: "Window views",
  window_days: "Window days",
  sold: "Sold",
  days_overdue: "Days overdue",
  last_seen: "Last seen",
};

const ALERT_TITLES = {
  account_stagnant: "Tài khoản gần như không tăng lượt xem",
  video_crash: "Video đang tăng nhưng tụt lượt xem mạnh",
  order_collapse: "Sản phẩm đang bán tốt nhưng giảm mạnh",
  order_breakout: "Đơn hàng của sản phẩm đang tăng nhanh",
  view_breakout: "Video tăng lượt xem đột biến - nên đẩy thêm",
  high_view_no_sold: "Lượt xem cao nhưng chưa bán được",
  account_overdue: "Tài khoản ngừng cập nhật dữ liệu",
};

function formatAlertNumber(value, maximumFractionDigits = 1) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "-";
  return number.toLocaleString("vi-VN", { maximumFractionDigits });
}

function getAlertText(alert) {
  const metrics = alert.metrics || {};
  const entity = alert.entity || {};
  const shop = entity.shop_name ? ` tại shop ${entity.shop_name}` : "";
  const account = entity.creator_name || "Tài khoản này";
  const title = ALERT_TITLES[alert.type] || alert.title;

  switch (alert.type) {
    case "account_stagnant":
      return {
        title,
        detail: `${account} chỉ tăng khoảng ${formatAlertNumber(metrics.recent_new_vv, 0)} lượt xem trong ${formatAlertNumber(metrics.span_days, 0)} ngày; trước đó trung bình ${formatAlertNumber(metrics.baseline_daily_vv, 0)} lượt xem/ngày.`,
      };
    case "video_crash":
      return {
        title,
        detail: `Video này giảm ${formatAlertNumber(metrics.drop_pct)}% lượt xem/ngày, từ khoảng ${formatAlertNumber(metrics.peak_daily_vv, 0)} xuống ${formatAlertNumber(metrics.latest_daily_vv, 0)}.`,
      };
    case "order_collapse":
      return {
        title,
        detail: `Sản phẩm${shop} giảm ${formatAlertNumber(metrics.drop_pct)}% lượng bán/ngày, từ ${formatAlertNumber(metrics.peak_daily_sold, 0)} xuống ${formatAlertNumber(metrics.latest_daily_sold, 0)}.`,
      };
    case "order_breakout":
      return {
        title,
        detail: `Sản phẩm${shop} có ${formatAlertNumber(metrics.latest_daily_orders, 0)} đơn ngày ${alert.report_date || "-"}, gấp ${formatAlertNumber(metrics.multiplier)} lần mức trung bình gần đây (${formatAlertNumber(metrics.avg_recent_orders)} đơn/ngày).`,
      };
    case "view_breakout":
      return {
        title,
        detail: `Video này đạt khoảng ${formatAlertNumber(metrics.latest_daily_vv, 0)} lượt xem ngày ${alert.report_date || "-"}, gấp ${formatAlertNumber(metrics.multiplier)} lần mức trung bình gần đây (${formatAlertNumber(metrics.avg_recent_vv, 0)} lượt xem/ngày).`,
      };
    case "high_view_no_sold":
      return {
        title,
        detail: `Sản phẩm${shop} có khoảng ${formatAlertNumber(metrics.window_vv, 0)} lượt xem trong ${formatAlertNumber(metrics.window_days, 0)} ngày nhưng chưa bán được. Cần kiểm tra nội dung, CTA, ưu đãi hoặc giá.`,
      };
    case "account_overdue":
      return {
        title,
        detail: `${account} chưa có dữ liệu mới trong ${formatAlertNumber(metrics.days_overdue, 0)} ngày; lần gần nhất là ${metrics.last_seen || "-"}.`,
      };
    default:
      return { title, detail: alert.detail };
  }
}

function alertSignature(alert) {
  if (alert?.alert_key) return alert.alert_key;
  const entity = alert.entity || {};
  return [
    alert.type,
    entity.video_id || "",
    entity.product || "",
    entity.creator_name || "",
    entity.shop_name || "",
    entity.user_name || "",
    alert.report_date || "",
  ].join("|");
}

function getSevColor(alert) {
  return alert.kind === "opportunity"
    ? OPPORTUNITY_COLOR
    : (SEVERITY_META[alert.severity] || SEVERITY_META.low).color;
}

function entityValue(alert, key) {
  return alert?.entity?.[key] || "";
}

function uniqueSelectOptions(values, allLabel) {
  const unique = [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b));
  return [{ value: "", label: allLabel }, ...unique.map((value) => ({ value, label: value }))];
}

export default function AlertsTab() {
  const { sortedShops, authUser, alertView, setAlertView } = useAppContext();
  const isAdmin = authUser?.role === "admin";
  const sellerOptions = [...new Set((sortedShops || []).map((shop) => shop.user_name).filter(Boolean))].sort();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const activeAlertTab = alertView?.kind === "negative" ? "negative" : "positive";
  const negTypeFilter = NEGATIVE_TYPE_KEYS.includes(alertView?.type) ? alertView.type : "all";
  const [sellerFilter, setSellerFilter] = useState([]);
  const [shopFilter, setShopFilter] = useState("");
  const [channelFilter, setChannelFilter] = useState("");
  const [scopeFilter, setScopeFilter] = useState("all");
  const [showHandled, setShowHandled] = useState(false);

  const selectAlertTab = (kind) => setAlertView({ kind, type: "all" });
  const selectNegativeType = (type) => setAlertView({ kind: "negative", type });

  const load = () => {
    setLoading(true);
    setError(null);
    apiFetch("/alerts")
      .then((payload) => {
        setData(payload);
      })
      .catch((e) => setError(e.message || "Unable to load alerts"))
      .finally(() => setLoading(false));
  };

  useEffect(load, []);

  const updateAlertStatus = async (alert, status) => {
    const alertKey = alertSignature(alert);
    const previous = data;
    setData((current) => ({
      ...current,
      alerts: (current?.alerts || []).map((item) => (
        alertSignature(item) === alertKey
          ? { ...item, status, is_overdue: false, handled_by: authUser?.username || null }
          : item
      )),
    }));
    try {
      await apiFetch("/alerts/state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          alert_key: alertKey,
          status,
          seller_name: alert.seller_name || alert?.entity?.user_name || null,
        }),
      });
    } catch (requestError) {
      setData(previous);
      setError(requestError.message || "Unable to update alert");
    }
  };

  const alerts = data?.alerts || [];
  const summary = data?.summary || { total: 0, by_type: {} };
  const daysBehind = data?.days_behind_today;

  const activeAlerts = useMemo(
    () => alerts.filter((alert) => (alert.status || "active") === "active"),
    [alerts]
  );
  const shopOptions = useMemo(() => {
    const alertShopNames = activeAlerts.map((alert) => entityValue(alert, "shop_name"));
    const configuredShopNames = (sortedShops || []).map((shop) => shop.shop_name);
    return uniqueSelectOptions([...configuredShopNames, ...alertShopNames], "All shops");
  }, [activeAlerts, sortedShops]);
  const channelOptions = useMemo(
    () => uniqueSelectOptions(activeAlerts.map((alert) => entityValue(alert, "creator_name")), "All channels"),
    [activeAlerts]
  );
  const entityFilteredAlerts = useMemo(
    () => activeAlerts.filter((alert) => {
      const seller = entityValue(alert, "user_name");
      const shop = entityValue(alert, "shop_name");
      const channel = entityValue(alert, "creator_name");
      if (sellerFilter.length > 0 && !sellerFilter.includes(seller)) return false;
      if (shopFilter && shop !== shopFilter) return false;
      if (channelFilter && channel !== channelFilter) return false;
      return true;
    }),
    [activeAlerts, channelFilter, sellerFilter, shopFilter]
  );
  const scopeCounts = useMemo(
    () => SCOPE_FILTERS.reduce(
      (counts, scope) => ({
        ...counts,
        [scope]: entityFilteredAlerts.filter((alert) => alert.scope === scope).length,
      }),
      { all: entityFilteredAlerts.length }
    ),
    [entityFilteredAlerts]
  );
  const filteredAlerts = useMemo(
    () => entityFilteredAlerts.filter((alert) => scopeFilter === "all" || alert.scope === scopeFilter),
    [entityFilteredAlerts, scopeFilter]
  );

  const posRows = useMemo(
    () => filteredAlerts.filter((alert) => alert.kind === "opportunity"),
    [filteredAlerts]
  );
  const negAll = useMemo(
    () => filteredAlerts.filter((alert) => alert.kind !== "opportunity"),
    [filteredAlerts]
  );
  const negRows = useMemo(
    () => negAll.filter((alert) => negTypeFilter === "all" || alert.type === negTypeFilter),
    [negAll, negTypeFilter]
  );
  const handledAll = useMemo(
    () => alerts.filter((alert) => (alert.status || "active") !== "active"),
    [alerts]
  );

  const activeRows = activeAlertTab === "positive" ? posRows : negRows;
  const table = useTableView(activeRows, {
    defaultPageSize: 10,
    resetKey: `alerts-${activeAlertTab}-${scopeFilter}-${negTypeFilter}-${sellerFilter.join("|")}-${shopFilter}-${channelFilter}-${handledAll.length}-${activeRows.length}`,
  });

  const generatedLabel = data?.generated_at
    ? formatReportingTime(data.generated_at)
    : null;
  const alertDelayDays = typeof daysBehind === "number" ? Math.max(daysBehind - 1, 0) : null;
  const hasAlertFilters = sellerFilter.length > 0 || Boolean(shopFilter) || Boolean(channelFilter) || scopeFilter !== "all" || negTypeFilter !== "all";
  const resetAlertFilters = () => {
    setSellerFilter([]);
    setShopFilter("");
    setChannelFilter("");
    setScopeFilter("all");
    selectNegativeType("all");
  };

  return (
    <div className="alerts-page">
      <div className="card alerts-overview-card">
        <div className="alert-page-header">
          <div className="alert-page-heading">
            <h2 className="alert-page-title">Abnormal Alerts</h2>
            <div className="alert-page-meta">
              {data?.data_latest_date ? `Latest data: ${data.data_latest_date}` : "-"}
              {summary.total > 0 && ` · ${summary.total} alerts`}
              {generatedLabel && ` · updated ${generatedLabel} (US, GMT-7)`}
            </div>
          </div>
          <button onClick={load} disabled={loading} className="btn alert-refresh-button">
            {loading ? "Loading..." : "Refresh"}
          </button>
        </div>

        {typeof alertDelayDays === "number" && alertDelayDays >= 1 && (
          <div className="alert-stale-banner">
            <span>Data is {alertDelayDays} day{alertDelayDays > 1 ? "s" : ""} behind today. Some no-upload alerts may reflect delayed system data, not only a single channel.</span>
          </div>
        )}

        <div className="alerts-toolbar">
          <div className="alerts-tab-bar">
            <button
              type="button"
              className={`alerts-kind-tab positive ${activeAlertTab === "positive" ? "active" : ""}`}
              onClick={() => selectAlertTab("positive")}
            >
              POSITIVE <span>{posRows.length}</span>
            </button>
            <button
              type="button"
              className={`alerts-kind-tab negative ${activeAlertTab === "negative" ? "active" : ""}`}
              onClick={() => selectAlertTab("negative")}
            >
              NEGATIVE <span>{negAll.length}</span>
            </button>
          </div>

          <div className="alerts-filter-grid">
            {isAdmin && (
              <MultiSelectDropdown
                label="Seller"
                options={sellerOptions}
                value={sellerFilter}
                onChange={setSellerFilter}
                placeholder="All sellers"
                minWidth={0}
                style={{ width: "100%", minWidth: 0 }}
              />
            )}
            <div className="alerts-filter-control">
              <label className="label">Shop</label>
              <SearchableSelect
                value={shopFilter}
                onChange={setShopFilter}
                placeholder="All shops"
                options={shopOptions}
              />
            </div>
            <div className="alerts-filter-control">
              <label className="label">Channel</label>
              <SearchableSelect
                value={channelFilter}
                onChange={setChannelFilter}
                placeholder="All channels"
                options={channelOptions}
              />
            </div>
            <button type="button" className="alerts-reset-button" onClick={resetAlertFilters} disabled={!hasAlertFilters}>
              Reset
            </button>
          </div>

          <div className="alerts-scope-filter">
            <span className="alert-filter-group-label">Scope</span>
            <div className="alerts-sub-chip-list">
              <SubChip active={scopeFilter === "all"} onClick={() => setScopeFilter("all")} label="All" count={scopeCounts.all} />
              {SCOPE_FILTERS.map((scope) => {
                const meta = SCOPE_META[scope];
                return (
                  <SubChip
                    key={scope}
                    active={scopeFilter === scope}
                    onClick={() => setScopeFilter(scope)}
                    label={meta.label}
                    count={scopeCounts[scope]}
                    color={meta.color}
                  />
                );
              })}
            </div>
          </div>

          {activeAlertTab === "negative" && (
            <div className="alerts-sub-chip-list alerts-negative-types">
              <SubChip active={negTypeFilter === "all"} onClick={() => selectNegativeType("all")} label="All" count={negAll.length} />
              {NEGATIVE_TYPE_KEYS.map((key) => {
                const meta = TYPE_META[key];
                const count = negAll.filter((alert) => alert.type === key).length;
                return (
                  <SubChip
                    key={key}
                    active={negTypeFilter === key}
                    onClick={() => selectNegativeType(key)}
                    label={meta.label}
                    count={count}
                    color={meta.color}
                  />
                );
              })}
            </div>
          )}
        </div>
      </div>

      {error ? (
        <div className="card" style={{ margin: 0, padding: 24, color: "#ef4444" }}>{error}</div>
      ) : loading ? (
        <div className="table-scroll-container alerts-table-shell">
          <div className="grid-title alerts-grid-title">Alert Feed</div>
          <table className="alerts-feed-table">
            <tbody>
              {[0, 1, 2, 3, 4].map((index) => (
                <tr key={index}>
                  <td style={{ padding: 8 }}><div style={{ height: 82, borderRadius: 8, background: "rgba(148,163,184,0.08)" }} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : table.totalRows === 0 ? (
        <div className="card" style={{ margin: 0, padding: 40, textAlign: "center", color: "var(--color-text-light)" }}>
          {alerts.length === 0 ? "No abnormal alerts detected." : "No alerts match the current filters."}
        </div>
      ) : (
        <div className="table-scroll-container alerts-table-shell">
          <div className="grid-title alerts-grid-title">
            {activeAlertTab === "positive" ? "Positive Alerts" : "Negative Alerts"}
          </div>
          <table className="alerts-feed-table">
            <tbody>
              {table.pageRows.map((alert) => (
                <tr key={alertSignature(alert)} className="alerts-split-row">
                  <td className="alerts-split-td" style={{ borderLeft: `3px solid ${getSevColor(alert)}` }}>
                    <AlertCell
                      alert={alert}
                      onResolve={() => updateAlertStatus(alert, "resolved")}
                      onDismiss={() => updateAlertStatus(alert, "dismissed")}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <TablePagination
            page={table.page} pageSize={table.pageSize} pageSizeOptions={table.pageSizeOptions}
            pageStart={table.pageStart} pageEnd={table.pageEnd}
            totalRows={table.totalRows} totalPages={table.totalPages}
            onPageChange={table.setPage} onPageSizeChange={table.setPageSize}
          />
        </div>
      )}

      {handledAll.length > 0 && (
        <div>
          <button onClick={() => setShowHandled((value) => !value)} className="alert-dismissed-toggle">
            {showHandled ? "Hide" : "Show"} Handled ({handledAll.length})
          </button>
          {showHandled && (
            <div className="alert-dismissed-list">
              {handledAll.map((alert) => (
                <div
                  key={alertSignature(alert)}
                  className="card alert-dismissed-card"
                  style={{ margin: 0, padding: "12px 16px", borderLeft: `3px solid ${getSevColor(alert)}` }}
                >
                  <AlertCell
                    alert={alert}
                    handledMode
                    onRestore={() => updateAlertStatus(alert, "active")}
                  />
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function AlertCell({ alert, onResolve, onDismiss, onRestore, handledMode }) {
  const [open, setOpen] = useState(false);
  const typeMeta = TYPE_META[alert.type] || { label: alert.type, color: "#94a3b8", bg: "rgba(148,163,184,0.1)", border: "rgba(148,163,184,0.2)" };
  const scopeMeta = SCOPE_META[alert.scope] || { label: alert.scope || "Alert", color: "#94a3b8" };
  const localizedText = getAlertText(alert);
  const entity = alert.entity || {};
  const metrics = Object.entries(alert.metrics || {});
  const entityTags = [
    entity.creator_name,
    entity.shop_name,
    entity.user_name,
    entity.product ? (entity.product.length > 28 ? `${entity.product.slice(0, 28)}...` : entity.product) : null,
    entity.video_id ? `video ${entity.video_id}` : null,
  ].filter(Boolean);

  return (
    <div className="alert-cell">
      <div className="alert-badge-row">
        <span
          className="alert-scope-badge"
          style={{ "--scope-color": scopeMeta.color }}
        >
          {scopeMeta.label}
        </span>
        <span
          className="alert-type-badge"
          style={{
            color: typeMeta.color,
            background: typeMeta.bg,
            borderColor: typeMeta.border,
          }}
        >
          {typeMeta.label}
        </span>
        {alert.is_overdue && <span className="alert-overdue-badge">Overdue</span>}
        {handledMode && (
          <span className={`alert-state-badge ${alert.status || "dismissed"}`}>
            {alert.status === "resolved" ? "Resolved" : "Dismissed"}
          </span>
        )}
      </div>

      <div className="alert-content-row">
        <div className="alert-message">
          <div className="alert-cell-title">{localizedText.title}</div>
          <div className="alert-cell-detail">{localizedText.detail}</div>
        </div>
        <div className="alert-time-stack">
          {alert.report_date && <span className="alert-report-date">Event: {alert.report_date}</span>}
          {alert.first_seen_at && (
            <span className="alert-report-date">
              Notified (US, GMT-7): {formatReportingDateTime(alert.first_seen_at)}
            </span>
          )}
        </div>
      </div>

      <div className="alert-entity-list">
        {entityTags.map((tag, index) => (
          <span key={`${tag}-${index}`} className="alert-entity-tag">{tag}</span>
        ))}
      </div>

      {open && metrics.length > 0 && (
        <div className="alert-metrics-grid">
          {metrics.map(([key, value]) => (
            <div key={key} className="alert-metric-card">
              <div className="alert-metric-label">{METRIC_LABELS[key] || key}</div>
              <div className="alert-metric-value">
                {typeof value === "number" ? value.toLocaleString("en-US") : String(value)}
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="alert-actions">
        {handledMode ? (
          <ActionBtn onClick={onRestore}>Restore</ActionBtn>
        ) : (
          <>
            {metrics.length > 0 && (
              <ActionBtn onClick={() => setOpen((value) => !value)} primary>{open ? "Hide" : "Details"}</ActionBtn>
            )}
            <ActionBtn onClick={onResolve} success>Resolved</ActionBtn>
            <ActionBtn onClick={onDismiss}>Dismiss</ActionBtn>
          </>
        )}
      </div>
    </div>
  );
}

function ActionBtn({ children, onClick, primary, success }) {
  return (
    <button onClick={onClick} className={`alert-action-button ${primary ? "primary" : ""} ${success ? "success" : ""}`}>
      {children}
    </button>
  );
}

function SubChip({ active, onClick, label, count, color }) {
  return (
    <button
      onClick={onClick}
      className={`alerts-sub-chip ${active ? "active" : ""}`}
      style={{ "--chip-color": color || "var(--color-text-muted)" }}
    >
      {label}
      {count > 0 && <span className="alerts-sub-chip-count">{count}</span>}
    </button>
  );
}
