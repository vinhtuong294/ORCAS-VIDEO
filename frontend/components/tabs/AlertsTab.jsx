import React, { useState, useEffect, useMemo } from "react";
import { createPortal } from "react-dom";
import { Clock3, X } from "lucide-react";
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

const REPORT_STATUS_FILTERS = [
  { value: "all", label: "All" },
  { value: "pending", label: "Pending" },
  { value: "overdue", label: "Overdue" },
  { value: "resolved", label: "Resolved" },
  { value: "dismissed", label: "Dismissed" },
];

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

function isAlertOverdueAt(alert, nowMs) {
  if ((alert?.status || "active") !== "active") return false;
  const deadline = new Date(alert?.deadline_at || "").getTime();
  return Number.isFinite(deadline) ? nowMs >= deadline : Boolean(alert?.is_overdue);
}

function alertLifecycleStatus(alert, nowMs) {
  const status = alert?.status || "active";
  if (status !== "active") return status;
  return isAlertOverdueAt(alert, nowMs) ? "overdue" : "pending";
}

function formatCountdown(deadlineAt, nowMs) {
  const deadlineMs = new Date(deadlineAt || "").getTime();
  if (!Number.isFinite(deadlineMs)) return "";
  const deltaMs = deadlineMs - nowMs;
  const totalMinutes = Math.floor(Math.abs(deltaMs) / 60000);
  if (totalMinutes < 1) return deltaMs >= 0 ? "Less than 1m left" : "Overdue by less than 1m";
  const days = Math.floor(totalMinutes / 1440);
  const hours = Math.floor((totalMinutes % 1440) / 60);
  const minutes = totalMinutes % 60;
  const parts = [
    days > 0 ? `${days}d` : null,
    hours > 0 || days > 0 ? `${hours}h` : null,
    `${minutes}m`,
  ].filter(Boolean).join(" ");
  return deltaMs >= 0 ? `${parts} left` : `Overdue by ${parts}`;
}

export default function AlertsTab() {
  const { sortedShops, authUser, alertView, setAlertView } = useAppContext();
  const isAdmin = authUser?.role === "admin";
  const isLead = authUser?.role === "lead";
  const sellerOptions = [...new Set((sortedShops || []).map((shop) => shop.user_name).filter(Boolean))].sort();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const activeAlertTab = ["negative", "report"].includes(alertView?.kind) ? alertView.kind : "positive";
  const negTypeFilter = NEGATIVE_TYPE_KEYS.includes(alertView?.type) ? alertView.type : "all";
  const [sellerFilter, setSellerFilter] = useState([]);
  const [shopFilter, setShopFilter] = useState("");
  const [channelFilter, setChannelFilter] = useState("");
  const [scopeFilter, setScopeFilter] = useState("all");
  const [reportStatusFilter, setReportStatusFilter] = useState("all");
  const [actionDialog, setActionDialog] = useState(null);
  const [actionSubmitting, setActionSubmitting] = useState(false);
  const [actionError, setActionError] = useState("");
  const [nowMs, setNowMs] = useState(() => Date.now());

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

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 30000);
    return () => window.clearInterval(timer);
  }, []);

  const updateAlertStatus = async (alert, status, note = null) => {
    const alertKey = alertSignature(alert);
    setActionSubmitting(true);
    setActionError("");
    try {
      const result = await apiFetch("/alerts/state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          alert_key: alertKey,
          status,
          seller_name: alert.seller_name || alert?.entity?.user_name || null,
          note,
        }),
      });
      setData((current) => ({
        ...current,
        alerts: (current?.alerts || []).map((item) => (
          alertSignature(item) === alertKey ? { ...item, ...result } : item
        )),
      }));
      setActionDialog(null);
      return true;
    } catch (requestError) {
      const message = requestError.message || "Unable to update alert";
      if (actionDialog) setActionError(message);
      else setError(message);
      return false;
    } finally {
      setActionSubmitting(false);
    }
  };

  const openActionDialog = (alert, status) => {
    setActionError("");
    setActionDialog({ alert, status });
  };

  const alerts = data?.alerts || [];
  const summary = data?.summary || { total: 0, by_type: {} };
  const daysBehind = data?.days_behind_today;

  const shopOptions = useMemo(() => {
    const alertShopNames = alerts.map((alert) => entityValue(alert, "shop_name"));
    const configuredShopNames = (sortedShops || []).map((shop) => shop.shop_name);
    return uniqueSelectOptions([...configuredShopNames, ...alertShopNames], "All shops");
  }, [alerts, sortedShops]);
  const channelOptions = useMemo(
    () => uniqueSelectOptions(alerts.map((alert) => entityValue(alert, "creator_name")), "All channels"),
    [alerts]
  );
  const entityFilteredAlerts = useMemo(
    () => alerts.filter((alert) => {
      const seller = entityValue(alert, "user_name");
      const shop = entityValue(alert, "shop_name");
      const channel = entityValue(alert, "creator_name");
      if (sellerFilter.length > 0 && !sellerFilter.includes(seller)) return false;
      if (shopFilter && shop !== shopFilter) return false;
      if (channelFilter && channel !== channelFilter) return false;
      return true;
    }),
    [alerts, channelFilter, sellerFilter, shopFilter]
  );
  const activeEntityFilteredAlerts = useMemo(
    () => entityFilteredAlerts.filter((alert) => (alert.status || "active") === "active"),
    [entityFilteredAlerts]
  );
  const scopeSourceAlerts = activeAlertTab === "report" ? entityFilteredAlerts : activeEntityFilteredAlerts;
  const scopeCounts = useMemo(
    () => SCOPE_FILTERS.reduce(
      (counts, scope) => ({
        ...counts,
        [scope]: scopeSourceAlerts.filter((alert) => alert.scope === scope).length,
      }),
      { all: scopeSourceAlerts.length }
    ),
    [scopeSourceAlerts]
  );
  const activeFilteredAlerts = useMemo(
    () => activeEntityFilteredAlerts.filter((alert) => scopeFilter === "all" || alert.scope === scopeFilter),
    [activeEntityFilteredAlerts, scopeFilter]
  );
  const reportBaseAlerts = useMemo(
    () => entityFilteredAlerts.filter((alert) => scopeFilter === "all" || alert.scope === scopeFilter),
    [entityFilteredAlerts, scopeFilter]
  );

  const posRows = useMemo(
    () => activeFilteredAlerts.filter((alert) => alert.kind === "opportunity"),
    [activeFilteredAlerts]
  );
  const negAll = useMemo(
    () => activeFilteredAlerts.filter((alert) => alert.kind !== "opportunity"),
    [activeFilteredAlerts]
  );
  const negRows = useMemo(
    () => negAll.filter((alert) => negTypeFilter === "all" || alert.type === negTypeFilter),
    [negAll, negTypeFilter]
  );
  const reportStatusCounts = useMemo(
    () => reportBaseAlerts.reduce((counts, alert) => {
      const status = alertLifecycleStatus(alert, nowMs);
      counts.all += 1;
      counts[status] += 1;
      return counts;
    }, { all: 0, pending: 0, overdue: 0, resolved: 0, dismissed: 0 }),
    [nowMs, reportBaseAlerts]
  );
  const reportRows = useMemo(
    () => reportBaseAlerts.filter((alert) => (
      reportStatusFilter === "all" || alertLifecycleStatus(alert, nowMs) === reportStatusFilter
    )),
    [nowMs, reportBaseAlerts, reportStatusFilter]
  );

  const activeRows = activeAlertTab === "positive" ? posRows : activeAlertTab === "negative" ? negRows : reportRows;
  const table = useTableView(activeRows, {
    defaultPageSize: 10,
    resetKey: `alerts-${activeAlertTab}-${scopeFilter}-${negTypeFilter}-${reportStatusFilter}-${sellerFilter.join("|")}-${shopFilter}-${channelFilter}-${activeRows.length}`,
  });

  const generatedLabel = data?.generated_at
    ? formatReportingTime(data.generated_at)
    : null;
  const alertDelayDays = typeof daysBehind === "number" ? Math.max(daysBehind - 1, 0) : null;
  const hasAlertFilters = sellerFilter.length > 0 || Boolean(shopFilter) || Boolean(channelFilter) || scopeFilter !== "all" || negTypeFilter !== "all" || reportStatusFilter !== "all";
  const resetAlertFilters = () => {
    setSellerFilter([]);
    setShopFilter("");
    setChannelFilter("");
    setScopeFilter("all");
    setReportStatusFilter("all");
    setAlertView((current) => ({ ...current, type: "all" }));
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
            <button
              type="button"
              className={`alerts-kind-tab report ${activeAlertTab === "report" ? "active" : ""}`}
              onClick={() => selectAlertTab("report")}
            >
              REPORT <span>{alerts.length}</span>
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

          {activeAlertTab === "report" && (
            <div className="alerts-sub-chip-list alerts-report-statuses">
              {REPORT_STATUS_FILTERS.map((filter) => (
                <SubChip
                  key={filter.value}
                  active={reportStatusFilter === filter.value}
                  onClick={() => setReportStatusFilter(filter.value)}
                  label={filter.label}
                  count={reportStatusCounts[filter.value]}
                  color={filter.value === "overdue" ? "#ef4444" : filter.value === "resolved" ? "#22c55e" : undefined}
                />
              ))}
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
            {activeAlertTab === "positive" ? "Positive Alerts" : activeAlertTab === "negative" ? "Negative Alerts" : "Alert Report"}
          </div>
          <table className="alerts-feed-table">
            <tbody>
              {table.pageRows.map((alert) => {
                const handledMode = (alert.status || "active") !== "active";
                return (
                  <tr key={alertSignature(alert)} className="alerts-split-row">
                    <td className="alerts-split-td" style={{ borderLeft: `3px solid ${getSevColor(alert)}` }}>
                      <AlertCell
                        alert={alert}
                        nowMs={nowMs}
                        handledMode={handledMode}
                        readOnly={isLead}
                        onResolve={() => openActionDialog(alert, "resolved")}
                        onDismiss={() => openActionDialog(alert, "dismissed")}
                        onRestore={() => updateAlertStatus(alert, "active")}
                      />
                    </td>
                  </tr>
                );
              })}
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

      {actionDialog && !isLead && (
        <AlertActionModal
          key={`${alertSignature(actionDialog.alert)}-${actionDialog.status}`}
          action={actionDialog}
          error={actionError}
          submitting={actionSubmitting}
          onClose={() => !actionSubmitting && setActionDialog(null)}
          onSubmit={(note) => updateAlertStatus(actionDialog.alert, actionDialog.status, note)}
        />
      )}
    </div>
  );
}

function AlertCell({ alert, onResolve, onDismiss, onRestore, handledMode, nowMs, readOnly }) {
  const [open, setOpen] = useState(false);
  const typeMeta = TYPE_META[alert.type] || { label: alert.type, color: "#94a3b8", bg: "rgba(148,163,184,0.1)", border: "rgba(148,163,184,0.2)" };
  const scopeMeta = SCOPE_META[alert.scope] || { label: alert.scope || "Alert", color: "#94a3b8" };
  const localizedText = getAlertText(alert);
  const entity = alert.entity || {};
  const metrics = Object.entries(alert.metrics || {});
  const lifecycleStatus = alertLifecycleStatus(alert, nowMs);
  const isOverdue = lifecycleStatus === "overdue";
  const countdown = formatCountdown(alert.deadline_at, nowMs);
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
        {!handledMode && isOverdue && <span className="alert-overdue-badge">Overdue</span>}
        {!handledMode && !isOverdue && (
          <span className="alert-state-badge pending">Pending</span>
        )}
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
          {alert.deadline_at && (
            <span className="alert-report-date">
              Deadline (US, GMT-7): {formatReportingDateTime(alert.deadline_at)}
            </span>
          )}
          {!handledMode && countdown && (
            <span className={`alert-countdown ${isOverdue ? "overdue" : ""}`}>
              <Clock3 size={12} aria-hidden="true" />
              {countdown}
            </span>
          )}
          {handledMode && alert.handled_at && (
            <span className="alert-report-date">
              Handled (US, GMT-7): {formatReportingDateTime(alert.handled_at)}
            </span>
          )}
        </div>
      </div>

      <div className="alert-entity-list">
        {entityTags.map((tag, index) => (
          <span key={`${tag}-${index}`} className="alert-entity-tag">{tag}</span>
        ))}
      </div>

      {handledMode && alert.handling_note && (
        <div className="alert-handling-note">
          <span>Note</span>
          <p>{alert.handling_note}</p>
          {alert.handled_by && <small>By {alert.handled_by}</small>}
        </div>
      )}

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
        {readOnly ? (
          metrics.length > 0 && (
            <ActionBtn onClick={() => setOpen((value) => !value)} primary>{open ? "Hide" : "Details"}</ActionBtn>
          )
        ) : handledMode ? (
          <ActionBtn onClick={onRestore}>Restore</ActionBtn>
        ) : (
          <>
            {metrics.length > 0 && (
              <ActionBtn onClick={() => setOpen((value) => !value)} primary>{open ? "Hide" : "Details"}</ActionBtn>
            )}
            <ActionBtn onClick={onResolve} success>Resolve</ActionBtn>
            <ActionBtn onClick={onDismiss}>Dismiss</ActionBtn>
          </>
        )}
      </div>
    </div>
  );
}

function AlertActionModal({ action, error, submitting, onClose, onSubmit }) {
  const [note, setNote] = useState("");
  const isResolve = action.status === "resolved";
  const title = isResolve ? "Resolve alert" : "Dismiss alert";

  useEffect(() => {
    const handleKeyDown = (event) => {
      if (event.key === "Escape" && !submitting) onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose, submitting]);

  const handleSubmit = (event) => {
    event.preventDefault();
    const value = note.trim();
    if (!value || submitting) return;
    onSubmit(value);
  };

  return createPortal(
    <div className="manage-modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="manage-modal alert-action-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="alert-action-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="manage-modal-header">
          <h2 id="alert-action-title">{title}</h2>
          <button type="button" className="account-modal-close" onClick={onClose} disabled={submitting} aria-label="Close">
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        <form className="manage-modal-form" onSubmit={handleSubmit}>
          <label className="manage-form-field">
            <span>{isResolve ? "Resolution note" : "Dismissal reason"}</span>
            <textarea
              className="input alert-action-note-input"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              maxLength={2000}
              placeholder={isResolve ? "What was done?" : "Why is this alert being dismissed?"}
              autoFocus
              required
            />
          </label>
          <div className="alert-action-note-meta">
            <span>{note.length} / 2000</span>
            {error && <span className="alert-action-modal-error">{error}</span>}
          </div>
          <div className="manage-modal-actions">
            <button type="button" className="alert-action-button" onClick={onClose} disabled={submitting}>Cancel</button>
            <button
              type="submit"
              className={`alert-action-button ${isResolve ? "success" : "danger"}`}
              disabled={!note.trim() || submitting}
            >
              {submitting ? "Saving..." : isResolve ? "Resolve" : "Dismiss"}
            </button>
          </div>
        </form>
      </section>
    </div>,
    document.body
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
