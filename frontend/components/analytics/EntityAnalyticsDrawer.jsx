import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { useAppContext } from "../../context/AppContext";
import { apiFetch } from "../../hooks/useApi";
import { getPeriodDateRange } from "../../utils/datePeriods";
import { getMediaEntityTitle, getMediaIdentityTitle } from "../../utils/mediaIdentity";
import { UI_COLORS } from "../../utils/semanticColors";
import PeriodFilter from "../shared/PeriodFilter";
import "../../styles/entity-analytics.css";

const METRIC_LABELS = {
  report_days: "Days with data",
  total_likes: "Total likes",
  total_comments: "Total comments",
  total_shares: "Total shares",
  total_new_followers: "New followers",
  total_v_to_l_clicks: "V-to-L clicks",
  total_product_impressions: "Product impressions",
  total_product_clicks: "Product clicks",
  total_unique_customers: "Unique customers",
  total_orders: "Total orders",
  total_items_sold: "Total items sold",
  total_sku_orders: "Total SKU orders",
  total_engagements: "Total engagements",
  avg_gpm: "Average GPM ($)",
  avg_ctr: "Average CTR",
  avg_vtl: "Average VTL",
  avg_vfr: "Average video finish rate",
  avg_ctor: "Average CTOR",
  avg_sku_ctor: "Average SKU CTOR",
  product_click_rate: "Product click rate",
  click_conversion_rate: "Click-to-order rate",
  avg_views_per_day: "Average views per day",
  attributed_gmv: "Attributed GMV",
  gmv_video: "Video GMV",
  gmv: "GMV",
  revenue: "Revenue",
  videos_posted: "New videos posted",
  video_count: "Videos observed",
  videos: "Videos observed",
  product_count: "Products",
  creator_count: "Creators",
  creators: "Creators",
  total_views: "Total views",
  views: "Views",
  view_count: "Views",
  orders: "Orders",
  order_count: "Orders",
  items_sold: "Items sold",
  units_sold: "Units sold",
  sales: "Sales",
  likes: "Likes",
  comments: "Comments",
  shares: "Shares",
  engagements: "Engagements",
  engagement_count: "Engagements",
  avg_views: "Average views",
  average_views: "Average views",
  avg_order_value: "Average order value",
  aov: "Average order value",
  engagement_rate: "Engagement rate",
  conversion_rate: "Conversion rate",
  click_through_rate: "Click-through rate",
  ctr: "Click-through rate",
  completion_rate: "Completion rate",
  vtl: "VTL",
  gmv_per_video: "GMV per video",
  gmv_per_1k_views: "GMV per 1K views",
  revenue_per_1k_views: "Revenue per 1K views",
  items_per_1k_views: "Items sold per 1K views",
  orders_per_1k_views: "Orders per 1K views",
  views_per_video: "Views per video",
  date: "Date",
  report_date: "Date",
  day: "Date",
  rank: "Rank",
  video_id: "Video ID",
  product_id: "Product ID",
  title: "Title",
  video_title: "Video",
  product_name: "Product",
  creator_name: "Creator",
  user_name: "Account",
  shop_name: "Shop",
};

const CURRENCY_KEYS = new Set([
  "attributed_gmv",
  "avg_gpm",
  "gmv_video",
  "gmv",
  "revenue",
  "attributed_revenue",
  "avg_order_value",
  "aov",
  "gmv_per_video",
  "gmv_per_1k_views",
  "revenue_per_1k_views",
]);

const IDENTITY_KEYS = new Set([
  "id",
  "entity_id",
  "entity_type",
  "entity_name",
  "display_name",
  "name",
  "title",
  "product_id",
  "video_id",
  "product_name",
  "video_title",
  "creator_name",
  "user_name",
  "shop_name",
]);

const DATE_KEYS = new Set(["date", "day", "report_date"]);

const ABSOLUTE_PRIORITY = [
  "attributed_gmv",
  "gmv_video",
  "gmv",
  "total_views",
  "total_orders",
  "total_items_sold",
  "total_sku_orders",
  "total_likes",
  "total_comments",
  "total_shares",
  "total_engagements",
  "total_new_followers",
  "total_product_impressions",
  "total_product_clicks",
  "total_unique_customers",
  "total_v_to_l_clicks",
  "views",
  "view_count",
  "orders",
  "order_count",
  "items_sold",
  "units_sold",
  "sales",
  "videos_posted",
  "video_count",
  "videos",
  "creator_count",
  "likes",
  "comments",
  "shares",
  "engagements",
  "engagement_count",
];

const ADDITIVE_METRIC_KEYS = new Set([
  "report_days",
  "attributed_gmv",
  "attributed_revenue",
  "gmv_video",
  "gmv",
  "revenue",
  "total_views",
  "total_orders",
  "total_items_sold",
  "total_sku_orders",
  "total_likes",
  "total_comments",
  "total_shares",
  "total_engagements",
  "total_new_followers",
  "total_product_impressions",
  "total_product_clicks",
  "total_v_to_l_clicks",
  "views",
  "view_count",
  "orders",
  "order_count",
  "items_sold",
  "units_sold",
  "sales",
  "videos_posted",
  "likes",
  "comments",
  "shares",
  "engagements",
  "engagement_count",
]);

const RATE_PRIORITY = [
  "engagement_rate",
  "conversion_rate",
  "product_click_rate",
  "click_conversion_rate",
  "avg_ctr",
  "avg_vtl",
  "avg_vfr",
  "avg_ctor",
  "avg_sku_ctor",
  "avg_gpm",
  "avg_views_per_day",
  "click_through_rate",
  "ctr",
  "completion_rate",
  "vtl",
  "avg_order_value",
  "aov",
  "avg_views",
  "average_views",
  "views_per_video",
  "gmv_per_video",
  "gmv_per_1k_views",
  "revenue_per_1k_views",
  "items_per_1k_views",
  "orders_per_1k_views",
];

const MAX_CHART_METRICS = 3;
const CHART_COLORS = [
  UI_COLORS?.primary || UI_COLORS?.accent || UI_COLORS?.info || "#3b82f6",
  UI_COLORS?.positive || UI_COLORS?.success || "#22c55e",
  UI_COLORS?.warning || "#f59e0b",
];

function toSnakeCase(value) {
  return String(value)
    .replace(/([a-z0-9])([A-Z])/g, "$1_$2")
    .replace(/[\s.-]+/g, "_")
    .replace(/_+/g, "_")
    .toLowerCase();
}

function flattenRecord(record, prefix = "", output = {}) {
  if (!record || typeof record !== "object" || Array.isArray(record)) {
    return output;
  }

  Object.entries(record).forEach(([rawKey, value]) => {
    const key = toSnakeCase(rawKey);
    const fullKey = prefix ? `${prefix}_${key}` : key;

    if (
      value &&
      typeof value === "object" &&
      !Array.isArray(value) &&
      !(value instanceof Date)
    ) {
      flattenRecord(value, fullKey, output);
    } else {
      output[fullKey] = value;
    }
  });

  return output;
}

function metricLabel(key) {
  if (METRIC_LABELS[key]) return METRIC_LABELS[key];

  return key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function isNumeric(value) {
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value !== "string" || value.trim() === "") return false;
  return Number.isFinite(Number(value));
}

function numericValue(value) {
  if (typeof value === "number") return value;
  if (typeof value === "string") {
    const normalized = value.replace(/[%₫,\s]/g, "");
    const parsed = Number(normalized);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function isRateMetric(key) {
  return (
    RATE_PRIORITY.includes(key) ||
    key.includes("rate") ||
    key.includes("ratio") ||
    key.includes("percent") ||
    key.includes("percentage") ||
    key === "vtl" ||
    key.startsWith("avg_") ||
    key.startsWith("average_") ||
    key.includes("_per_")
  );
}

function isPercentageMetric(key) {
  return (
    ["avg_ctr", "avg_vtl", "avg_vfr", "avg_ctor", "avg_sku_ctor"].includes(key) ||
    key.includes("rate") ||
    key.includes("ratio") ||
    key.includes("percent") ||
    key.includes("percentage") ||
    key === "ctr" ||
    key === "vtl"
  );
}

function isCurrencyMetric(key) {
  return (
    CURRENCY_KEYS.has(key) ||
    key.endsWith("_gmv") ||
    key.startsWith("gmv_") ||
    key.includes("revenue") ||
    key.includes("value")
  );
}

function chartAxisGroup(key) {
  if (isCurrencyMetric(key)) return 'currency';
  if (isPercentageMetric(key)) return 'percentage';
  return 'number';
}

function chartDataKey(key) {
  return `__chart_${key}`;
}

function formatCompactNumber(value) {
  return new Intl.NumberFormat("en-US", {
    notation: Math.abs(value) >= 10000 ? "compact" : "standard",
    maximumFractionDigits: Math.abs(value) >= 1000 ? 1 : 2,
  }).format(value);
}

function formatMetricValue(key, rawValue, compact = false) {
  if (rawValue === null || rawValue === undefined || rawValue === "") return "—";

  const value = numericValue(rawValue);
  if (value === null) return String(rawValue);

  if (isCurrencyMetric(key)) {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: "USD",
      notation: compact && Math.abs(value) >= 10000 ? "compact" : "standard",
      maximumFractionDigits: 2,
    }).format(value);
  }

  if (isPercentageMetric(key)) {
    const percentage = value * 100;
    return `${new Intl.NumberFormat("en-US", {
      maximumFractionDigits: 2,
    }).format(percentage)}%`;
  }

  return compact
    ? formatCompactNumber(value)
    : new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(value);
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(`${String(value).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("en-US", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  }).format(date);
}

function toIsoDate(value) {
  if (!value) return "";
  if (typeof value === "string") return value.slice(0, 10);
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
}

function orderKeys(keys, priority) {
  const uniqueKeys = [...new Set(keys)];
  const priorityIndex = new Map(priority.map((key, index) => [key, index]));

  return uniqueKeys.sort((left, right) => {
    const leftIndex = priorityIndex.has(left) ? priorityIndex.get(left) : Infinity;
    const rightIndex = priorityIndex.has(right) ? priorityIndex.get(right) : Infinity;
    if (leftIndex !== rightIndex) return leftIndex - rightIndex;
    return metricLabel(left).localeCompare(metricLabel(right), "en");
  });
}

function unpackResponse(rawResponse) {
  if (
    rawResponse?.data &&
    typeof rawResponse.data === "object" &&
    !rawResponse.summary &&
    !rawResponse.daily
  ) {
    return rawResponse.data;
  }
  return rawResponse || {};
}

function normalizeAnalytics(rawResponse) {
  const payload = unpackResponse(rawResponse);
  const daily = Array.isArray(payload.daily)
    ? payload.daily.map((row) => flattenRecord(row))
    : [];
  const topVideos = Array.isArray(payload.top_videos)
    ? payload.top_videos.map((row) => flattenRecord(row))
    : [];

  return {
    entity: payload.entity || {},
    range: payload.range || {},
    summary: flattenRecord(payload.summary || {}),
    previousSummary: flattenRecord(payload.previous_summary || {}),
    deltas: payload.deltas || {},
    daily,
    topVideos,
    dataQuality: payload.data_quality || {},
  };
}

function extractDelta(deltas, key, currentValue, previousValue) {
  const direct =
    deltas?.[key] ??
    deltas?.[toSnakeCase(key)] ??
    deltas?.[`${key}_delta`] ??
    deltas?.[`${key}_change`];

  if (direct !== undefined && direct !== null) {
    if (typeof direct === "object") {
      const changePct = numericValue(direct.change_pct);
      if (changePct !== null) {
        return changePct * 100;
      }
      const candidate =
        direct.percent ??
        direct.percentage ??
        direct.pct ??
        direct.change_percent ??
        direct.delta_percent ??
        direct.value;
      const parsed = numericValue(candidate);
      if (parsed !== null) return parsed;
    } else {
      const parsed = numericValue(direct);
      if (parsed !== null) return parsed;
    }
  }

  const current = numericValue(currentValue);
  const previous = numericValue(previousValue);
  if (current === null || previous === null || previous === 0) return null;
  return ((current - previous) / Math.abs(previous)) * 100;
}

function DeltaBadge({ value, neutral = false, isNew = false }) {
  if (neutral) {
    return (
      <span className="entity-analytics-delta entity-analytics-delta--neutral">
        Neutral
      </span>
    );
  }

  if (isNew) {
    return (
      <span className="entity-analytics-delta entity-analytics-delta--positive">
        New
      </span>
    );
  }

  if (value === null || value === undefined || !Number.isFinite(value)) {
    return (
      <span className="entity-analytics-delta entity-analytics-delta--neutral">
        No previous period
      </span>
    );
  }

  const state = value > 0 ? "positive" : value < 0 ? "negative" : "neutral";
  const arrow = value > 0 ? "↑" : value < 0 ? "↓" : "•";

  return (
    <span
      className={`entity-analytics-delta entity-analytics-delta--${state}`}
      aria-label={`${value > 0 ? "Increase" : value < 0 ? "Decrease" : "No change"} ${Math.abs(
        value
      ).toFixed(1)} percent vs previous period`}
    >
      {arrow} {Math.abs(value).toLocaleString("en-US", { maximumFractionDigits: 1 })}%
    </span>
  );
}

function MetricCard({ metricKey, value, previousValue, deltas, headline = false }) {
  const isNeutralVtl =
    ["avg_vtl", "vtl"].includes(metricKey) && numericValue(value) === 0;
  const delta = extractDelta(deltas, metricKey, value, previousValue);
  const current = numericValue(value);
  const previous = numericValue(previousValue);
  const isNew =
    !isNeutralVtl &&
    current !== null &&
    current > 0 &&
    previous === 0;

  return (
    <article
      className={`entity-analytics-kpi-card${
        headline ? " entity-analytics-kpi-card--headline" : ""
      }`}
    >
      <span className="entity-analytics-kpi-label">{metricLabel(metricKey)}</span>
      <strong className="entity-analytics-kpi-value">
        {formatMetricValue(metricKey, value, true)}
      </strong>
      <DeltaBadge value={delta} neutral={isNeutralVtl} isNew={isNew} />
    </article>
  );
}

function LoadingState() {
  return (
    <div
      className="entity-analytics-state entity-analytics-state--loading"
      role="status"
      aria-live="polite"
    >
      <span className="entity-analytics-spinner" aria-hidden="true" />
      <span>Loading analytics…</span>
    </div>
  );
}

function EmptyState() {
  return (
    <div className="entity-analytics-state entity-analytics-state--empty">
      <span className="entity-analytics-state-icon" aria-hidden="true">
        ◌
      </span>
      <strong>No data for this time range</strong>
      <span>Choose a different time range to view analytics.</span>
    </div>
  );
}

function ErrorState({ message, onRetry }) {
  return (
    <div
      className="entity-analytics-state entity-analytics-state--error"
      role="alert"
    >
      <strong>Unable to load analytics</strong>
      <span>{message || "An unknown error occurred."}</span>
      <button
        className="entity-analytics-retry-button"
        type="button"
        onClick={onRetry}
      >
        Try again
      </button>
    </div>
  );
}

function QualityValue({ metricKey, value }) {
  if (value === null || value === undefined || value === "") return <span>—</span>;

  if (Array.isArray(value)) {
    if (!value.length) return <span>None</span>;
    return (
      <ul className="entity-analytics-quality-list">
        {value.map((item, index) => (
          <li className="entity-analytics-quality-list-item" key={`${String(item)}-${index}`}>
            {typeof item === "object" ? JSON.stringify(item) : String(item)}
          </li>
        ))}
      </ul>
    );
  }

  if (typeof value === "object") {
    return (
      <dl className="entity-analytics-quality-details">
        {Object.entries(value).map(([key, nestedValue]) => (
          <div className="entity-analytics-quality-detail" key={key}>
            <dt>{metricLabel(toSnakeCase(key))}</dt>
            <dd>
              {isNumeric(nestedValue)
                ? formatMetricValue(toSnakeCase(key), nestedValue)
                : String(nestedValue ?? "—")}
            </dd>
          </div>
        ))}
      </dl>
    );
  }

  if (typeof value === "boolean") {
    return <span>{value ? "Yes" : "No"}</span>;
  }

  if (typeof value === "number") {
    return <span>{formatMetricValue(metricKey, value)}</span>;
  }

  return <span>{String(value)}</span>;
}

function DataQuality({ quality }) {
  if (!quality || (typeof quality === "object" && !Object.keys(quality).length)) {
    return null;
  }

  const normalized = Object.entries(quality);
  const preferredOrder = ["coverage", "missing", "missing_fields", "unavailable"];
  normalized.sort(([left], [right]) => {
    const leftIndex = preferredOrder.indexOf(toSnakeCase(left));
    const rightIndex = preferredOrder.indexOf(toSnakeCase(right));
    return (leftIndex < 0 ? Infinity : leftIndex) - (rightIndex < 0 ? Infinity : rightIndex);
  });

  return (
    <section
      className="entity-analytics-section entity-analytics-quality"
      aria-labelledby="entity-analytics-quality-title"
    >
      <div className="entity-analytics-section-heading">
        <div className="entity-analytics-section-copy">
          <h3 id="entity-analytics-quality-title">Data quality</h3>
          <p>Coverage and limitations to consider when reading this report.</p>
        </div>
      </div>
      <div className="entity-analytics-quality-grid">
        {normalized.map(([key, value]) => (
          <article className="entity-analytics-quality-card" key={key}>
            <h4>{metricLabel(toSnakeCase(key))}</h4>
            <QualityValue metricKey={toSnakeCase(key)} value={value} />
          </article>
        ))}
      </div>
    </section>
  );
}

function FullTable({ rows, columns, label }) {
  if (!rows.length || !columns.length) return null;

  return (
    <div className="entity-analytics-table-scroll" tabIndex="0" role="region" aria-label={label}>
      <table className="entity-analytics-table">
        <thead>
          <tr>
            {columns.map((key) => (
              <th scope="col" key={key}>
                {metricLabel(key)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={row.id || row.video_id || row.date || row.report_date || rowIndex}>
              {columns.map((key) => (
                <td key={key}>
                  {DATE_KEYS.has(key)
                    ? formatDate(row[key])
                    : isNumeric(row[key])
                      ? formatMetricValue(key, row[key])
                      : String(row[key] ?? "—")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function EntityAnalyticsAction({ entityType, onClick }) {
  const normalizedType = entityType === "video" ? "video" : "product";

  return (
    <button
      type="button"
      className="media-identity-cell__action entity-analytics-trigger"
      onClick={onClick}
      aria-haspopup="dialog"
      aria-label={"View " + normalizedType + " analytics"}
      title={`View ${normalizedType} analytics`}
    >
      View analytics
    </button>
  );
}

export default function EntityAnalyticsDrawer({ entityType, entity, onClose }) {
  const { dbStatus, availableMonths } = useAppContext();
  const dates = dbStatus?.dates || [];
  const [period, setPeriod] = useState("7");
  const [customRange, setCustomRange] = useState({
    startDate: "",
    endDate: "",
  });
  const [analytics, setAnalytics] = useState(null);
  const [status, setStatus] = useState("loading");
  const [error, setError] = useState("");
  const [retryToken, setRetryToken] = useState(0);
  const [selectedChartMetrics, setSelectedChartMetrics] = useState([]);
  const [isMetricPopoverOpen, setIsMetricPopoverOpen] = useState(false);
  const [chartMode, setChartMode] = useState("daily");
  const dialogRef = useRef(null);
  const metricPickerRef = useRef(null);
  const metricPickerTriggerRef = useRef(null);

  const normalizedEntityType = entityType === "video" ? "video" : "product";
  const isLifetimeRange = period === "ALL";
  const sourceEntity = entity || {};
  const entityId =
    sourceEntity.entity_id ??
    (normalizedEntityType === "video" ? sourceEntity.video_id : sourceEntity.product_id) ??
    sourceEntity.id ??
    "";
  const entityName = getMediaEntityTitle(
    sourceEntity,
    normalizedEntityType,
    entityId
  );
  const displayName = getMediaIdentityTitle(
    analytics?.entity?.display_name || entityName,
    entityId,
    normalizedEntityType
  );

  const resolvedRange = useMemo(() => {
    let result = {};
    try {
      result =
        getPeriodDateRange(
          dates,
          period,
          customRange.startDate,
          customRange.endDate
        ) || {};
    } catch {
      result = {};
    }

    let startDate = toIsoDate(
      result.startDate ?? result.start_date ?? result.start ?? result?.[0]
    );
    let endDate = toIsoDate(result.endDate ?? result.end_date ?? result.end ?? result?.[1]);

    if (!endDate) {
      const availableEnd = dates.length ? dates[dates.length - 1] : new Date();
      endDate = toIsoDate(availableEnd);
    }

    if (!startDate) {
      const end = new Date(`${endDate}T00:00:00`);
      const parsedPeriodDays = Number(period);
      const windowDays =
        Number.isFinite(parsedPeriodDays) && parsedPeriodDays > 0
          ? parsedPeriodDays
          : 7;
      end.setDate(end.getDate() - (windowDays - 1));
      startDate = toIsoDate(end);
    }

    return { startDate, endDate };
  }, [customRange.endDate, customRange.startDate, dates, period]);

  const fetchAnalytics = useCallback(
    async (signal) => {
      setStatus("loading");
      setError("");

      const params = new URLSearchParams({
        entity_type: normalizedEntityType,
        entity_id: String(entityId),
        entity_name: String(entityName),
        user_name: String(sourceEntity.user_name ?? sourceEntity.seller ?? ""),
        shop_name: String(sourceEntity.shop_name ?? ""),
      });

      if (isLifetimeRange) {
        params.set("range_mode", "lifetime");
      } else {
        params.set("start_date", resolvedRange.startDate);
        params.set("end_date", resolvedRange.endDate);
      }

      if (normalizedEntityType === "video") {
        params.set("creator_name", String(sourceEntity.creator_name ?? ""));
      }

      try {
        const response = await apiFetch(`/reports/entity-analytics?${params.toString()}`, {
          signal,
        });
        if (signal.aborted) return;

        if (response && typeof response.ok === "boolean" && !response.ok) {
          let failureMessage = `Request failed (${response.status})`;
          try {
            const failureBody = await response.json();
            failureMessage = failureBody?.detail || failureBody?.message || failureMessage;
          } catch {
            // Keep the status-based message when the response has no JSON body.
          }
          throw new Error(failureMessage);
        }

        const body =
          response && typeof response.json === "function" ? await response.json() : response;
        if (signal.aborted) return;

        setAnalytics(normalizeAnalytics(body));
        setStatus("success");
      } catch (requestError) {
        if (signal.aborted || requestError?.name === "AbortError") return;
        setAnalytics(null);
        setStatus("error");
        setError(requestError?.message || "Unable to connect to the server.");
      }
    },
    [
      entityId,
      entityName,
      isLifetimeRange,
      normalizedEntityType,
      resolvedRange.endDate,
      resolvedRange.startDate,
      retryToken,
      sourceEntity.creator_name,
      sourceEntity.shop_name,
      sourceEntity.seller,
      sourceEntity.user_name,
    ]
  );

  useEffect(() => {
    const controller = new AbortController();
    fetchAnalytics(controller.signal);
    return () => controller.abort();
  }, [fetchAnalytics]);

  useEffect(() => {
    const previousActiveElement = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const focusableSelector =
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
    const getFocusableElements = () => {
      const containers = [
        dialogRef.current,
        document.querySelector(".period-picker-popover"),
      ].filter(Boolean);
      return containers
        .flatMap((container) => [...container.querySelectorAll(focusableSelector)])
        .filter((element) => element.getAttribute("aria-hidden") !== "true");
    };

    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        if (
          event.defaultPrevented ||
          document.querySelector(".period-picker-popover") ||
          document.querySelector(".entity-analytics-metric-popover")
        ) {
          return;
        }
        onClose?.();
        return;
      }

      if (event.key !== "Tab") {
        return;
      }

      const focusableElements = getFocusableElements();
      if (!focusableElements.length) {
        event.preventDefault();
        dialogRef.current?.focus();
        return;
      }

      const firstElement = focusableElements[0];
      const lastElement = focusableElements[focusableElements.length - 1];
      const activeElement = document.activeElement;

      if (event.shiftKey && (activeElement === firstElement || !focusableElements.includes(activeElement))) {
        event.preventDefault();
        lastElement.focus();
      } else if (!event.shiftKey && activeElement === lastElement) {
        event.preventDefault();
        firstElement.focus();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    window.requestAnimationFrame(() => dialogRef.current?.focus());

    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", handleKeyDown);
      if (previousActiveElement instanceof HTMLElement) previousActiveElement.focus();
    };
  }, [onClose]);

  useEffect(() => {
    if (!isMetricPopoverOpen) return undefined;

    const handlePointerDown = (event) => {
      if (!metricPickerRef.current?.contains(event.target)) {
        setIsMetricPopoverOpen(false);
      }
    };
    const handleMetricPickerKeyDown = (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      setIsMetricPopoverOpen(false);
      window.requestAnimationFrame(() => metricPickerTriggerRef.current?.focus());
    };

    document.addEventListener("pointerdown", handlePointerDown, true);
    document.addEventListener("keydown", handleMetricPickerKeyDown, true);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown, true);
      document.removeEventListener("keydown", handleMetricPickerKeyDown, true);
    };
  }, [isMetricPopoverOpen]);

  const summaryEntries = useMemo(() => {
    if (!analytics) return [];
    return Object.entries(analytics.summary).filter(
      ([key, value]) => !IDENTITY_KEYS.has(key) && (value == null || isNumeric(value))
    );
  }, [analytics]);

  const absoluteSummaryEntries = useMemo(
    () =>
      orderKeys(
        summaryEntries.filter(([key]) => !isRateMetric(key)).map(([key]) => key),
        ABSOLUTE_PRIORITY
      ).map((key) => [key, analytics?.summary?.[key]]),
    [analytics, summaryEntries]
  );

  const efficiencySummaryEntries = useMemo(
    () =>
      orderKeys(
        summaryEntries.filter(([key]) => isRateMetric(key)).map(([key]) => key),
        RATE_PRIORITY
      ).map((key) => [key, analytics?.summary?.[key]]),
    [analytics, summaryEntries]
  );

  const dailyColumns = useMemo(() => {
    if (!analytics?.daily?.length) return [];
    const keys = analytics.daily.flatMap((row) => Object.keys(row));
    return orderKeys(keys, [
      "date",
      "report_date",
      "day",
      ...ABSOLUTE_PRIORITY,
      ...RATE_PRIORITY,
    ]);
  }, [analytics]);

  const chartMetrics = useMemo(
    () =>
      orderKeys(
        dailyColumns.filter(
          (key) =>
            !DATE_KEYS.has(key) &&
            !IDENTITY_KEYS.has(key) &&
            analytics?.daily?.some((row) => isNumeric(row[key]))
        ),
        [...ABSOLUTE_PRIORITY, ...RATE_PRIORITY]
      ),
    [analytics, dailyColumns]
  );

  const additiveChartMetrics = useMemo(
    () => chartMetrics.filter((key) => ADDITIVE_METRIC_KEYS.has(key)),
    [chartMetrics]
  );
  const absoluteChartMetrics = useMemo(
    () =>
      chartMetrics.filter(
        (key) => !ADDITIVE_METRIC_KEYS.has(key) && !isRateMetric(key)
      ),
    [chartMetrics]
  );
  const rateChartMetrics = useMemo(
    () => chartMetrics.filter((key) => isRateMetric(key)),
    [chartMetrics]
  );

  const chartMetricGroups = useMemo(
    () =>
      [
        { label: "Additive metrics", metrics: additiveChartMetrics },
        { label: "Absolute metrics", metrics: absoluteChartMetrics },
        { label: "Rates and efficiency", metrics: rateChartMetrics },
      ].filter((group) => group.metrics.length),
    [absoluteChartMetrics, additiveChartMetrics, rateChartMetrics]
  );

  useEffect(() => {
    setSelectedChartMetrics((currentMetrics) => {
      if (!chartMetrics.length) return currentMetrics.length ? [] : currentMetrics;

      const retainedMetrics = currentMetrics
        .filter((key) => chartMetrics.includes(key))
        .slice(0, MAX_CHART_METRICS);

      if (!retainedMetrics.length) {
        retainedMetrics.push(
          chartMetrics.includes("attributed_gmv") ? "attributed_gmv" : chartMetrics[0]
        );
      }

      const selectionIsUnchanged =
        retainedMetrics.length === currentMetrics.length &&
        retainedMetrics.every((key, index) => key === currentMetrics[index]);
      return selectionIsUnchanged ? currentMetrics : retainedMetrics;
    });
  }, [chartMetrics]);

  const toggleChartMetric = useCallback((metricKey) => {
    setSelectedChartMetrics((currentMetrics) => {
      if (currentMetrics.includes(metricKey)) {
        return currentMetrics.length === 1
          ? currentMetrics
          : currentMetrics.filter((key) => key !== metricKey);
      }

      return currentMetrics.length >= MAX_CHART_METRICS
        ? currentMetrics
        : [...currentMetrics, metricKey];
    });
  }, []);

  const canUseCumulative =
    selectedChartMetrics.length > 0 &&
    selectedChartMetrics.every((key) => ADDITIVE_METRIC_KEYS.has(key));

  useEffect(() => {
    if (!canUseCumulative && chartMode !== "daily") {
      setChartMode("daily");
    }
  }, [canUseCumulative, chartMode]);

  const effectiveChartMode = canUseCumulative ? chartMode : "daily";

  const chartDateKey =
    dailyColumns.find((key) => DATE_KEYS.has(key)) || dailyColumns[0] || "date";

  const chartAxisGroups = useMemo(
    () => [...new Set(selectedChartMetrics.map((key) => chartAxisGroup(key)))],
    [selectedChartMetrics]
  );

  const chartRows = useMemo(() => {
    const observedRows = (analytics?.daily || []).map((row) => ({
      ...row,
      __dateLabel: formatDate(row[chartDateKey]),
    }));
    const missingRows = (analytics?.dataQuality?.missing_dates || []).map((missingDate) => ({
      [chartDateKey]: missingDate,
      __dateLabel: formatDate(missingDate),
      __missing: true,
    }));
    const sortedRows = [...observedRows, ...missingRows].sort((left, right) =>
      String(left[chartDateKey] || "").localeCompare(String(right[chartDateKey] || ""))
    );
    const runningTotals = Object.fromEntries(
      selectedChartMetrics.map((key) => [key, 0])
    );

    return sortedRows.map((row) => {
      const chartValues = {};

      selectedChartMetrics.forEach((metricKey) => {
        const value = row.__missing ? null : numericValue(row[metricKey]);
        if (value === null) {
          chartValues[chartDataKey(metricKey)] = null;
          return;
        }

        if (effectiveChartMode === "cumulative") {
          runningTotals[metricKey] += value;
          chartValues[chartDataKey(metricKey)] = runningTotals[metricKey];
          return;
        }

        chartValues[chartDataKey(metricKey)] = value;
      });

      return { ...row, ...chartValues };
    });
  }, [analytics, chartDateKey, effectiveChartMode, selectedChartMetrics]);

  const chartModeLabel = effectiveChartMode === "cumulative" ? "Cumulative" : "Daily";
  const chartSelectionLabel = selectedChartMetrics.map(metricLabel).join(", ");

  const topVideoColumns = useMemo(() => {
    if (!analytics?.topVideos?.length) return [];
    return orderKeys(
      analytics.topVideos.flatMap((row) => Object.keys(row)),
      [
        "rank",
        "video_title",
        "title",
        "creator_name",
        "total_views",
        "views",
        "attributed_gmv",
        "gmv_video",
        "orders",
        "items_sold",
        ...RATE_PRIORITY,
      ]
    );
  }, [analytics]);

  const hasContent =
    Boolean(analytics?.daily?.length) || Boolean(analytics?.topVideos?.length);

  const vtlIsZero = efficiencySummaryEntries.some(
    ([key, value]) => ["avg_vtl", "vtl"].includes(key) && numericValue(value) === 0
  );

  const handleBackdropClick = (event) => {
    if (event.target === event.currentTarget) onClose?.();
  };

  if (typeof document === "undefined") return null;

  return createPortal(
    <div
      className="entity-analytics-backdrop"
      onMouseDown={handleBackdropClick}
      role="presentation"
    >
      <aside
        className="entity-analytics-drawer"
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="entity-analytics-title"
        tabIndex="-1"
      >
        <header className="entity-analytics-header">
          <div className="entity-analytics-header-copy">
            <span className="entity-analytics-eyebrow">
              {normalizedEntityType === "video" ? "Video analytics" : "Product analytics"}
            </span>
            <h2 id="entity-analytics-title">{displayName}</h2>
            {normalizedEntityType === "video" && sourceEntity.creator_name ? (
              <p className="entity-analytics-scope">
                Creator: {sourceEntity.creator_name}
              </p>
            ) : null}
          </div>
          <button
            className="entity-analytics-close-button"
            type="button"
            aria-label="Close analytics"
            onClick={onClose}
          >
            ×
          </button>
        </header>

        <div className="entity-analytics-toolbar">
          <PeriodFilter
            label="Time range"
            value={period}
            onChange={setPeriod}
            dates={dates}
            availableMonths={availableMonths}
            allTimeLabel="Full lifecycle"
            customStartDate={customRange.startDate}
            customEndDate={customRange.endDate}
            onCustomStartDateChange={(startDate) =>
              setCustomRange((current) => ({ ...current, startDate }))
            }
            onCustomEndDateChange={(endDate) =>
              setCustomRange((current) => ({ ...current, endDate }))
            }
            minWidth={220}
          />
          <span className="entity-analytics-range" aria-live="polite">
            {isLifetimeRange ? (
              <>
                {"Full lifecycle: "}
                {status === "success" &&
                analytics?.range?.mode === "lifetime" &&
                analytics?.range?.start_date &&
                analytics?.range?.end_date ? (
                  <>
                    {formatDate(analytics.range.start_date)}
                    {" – "}
                    {formatDate(analytics.range.end_date)}
                  </>
                ) : status === "error" ? (
                  "Not available"
                ) : (
                  "Determining…"
                )}
              </>
            ) : (
              <>
                {formatDate(analytics?.range?.start_date || resolvedRange.startDate)}
                {" – "}
                {formatDate(analytics?.range?.end_date || resolvedRange.endDate)}
              </>
            )}
          </span>
        </div>

        <main className="entity-analytics-content">
          {status === "loading" ? <LoadingState /> : null}
          {status === "error" ? (
            <ErrorState
              message={error}
              onRetry={() => setRetryToken((current) => current + 1)}
            />
          ) : null}
          {status === "success" && !hasContent ? <EmptyState /> : null}

          {status === "success" && hasContent ? (
            <>
              {chartMetrics.length && selectedChartMetrics.length ? (
                <section
                  className="entity-analytics-section entity-analytics-trend"
                  aria-labelledby="entity-analytics-trend-title"
                >
                  <div className="entity-analytics-section-heading">
                    <div className="entity-analytics-section-copy">
                      <h3 id="entity-analytics-trend-title">Growth over time</h3>
                      <p id="entity-analytics-trend-description">
                        Compare up to three metrics in the same chart.
                      </p>
                    </div>
                  </div>
                  {selectedChartMetrics.some((metricKey) =>
                    ["video_count", "videos_posted"].includes(metricKey)
                  ) ? (
                    <p className="entity-analytics-neutral-note" role="note">
                      New videos posted uses each video&apos;s post date. Videos observed
                      counts distinct videos present in that day&apos;s report snapshot;
                      it does not mean newly uploaded videos.
                    </p>
                  ) : null}
                  <div className="entity-analytics-chart-controls">
                    <div
                      className="entity-analytics-chart-field entity-analytics-metric-picker"
                      ref={metricPickerRef}
                    >
                      <span
                        className="entity-analytics-chart-control-label"
                        id="entity-analytics-chart-metrics-label"
                      >
                        Metrics
                      </span>
                      <button
                        className="entity-analytics-metric-trigger"
                        type="button"
                        ref={metricPickerTriggerRef}
                        aria-haspopup="dialog"
                        aria-expanded={isMetricPopoverOpen}
                        aria-controls="entity-analytics-metric-popover"
                        aria-labelledby="entity-analytics-chart-metrics-label entity-analytics-metric-trigger-summary"
                        onClick={() => setIsMetricPopoverOpen((isOpen) => !isOpen)}
                      >
                        <span
                          className="entity-analytics-metric-trigger-summary"
                          id="entity-analytics-metric-trigger-summary"
                        >
                          {chartSelectionLabel}
                        </span>
                        <span className="entity-analytics-metric-count" aria-hidden="true">
                          {selectedChartMetrics.length}/{MAX_CHART_METRICS}
                        </span>
                        <span className="entity-analytics-metric-chevron" aria-hidden="true">
                          ▾
                        </span>
                      </button>
                      {isMetricPopoverOpen ? (
                        <div
                          className="entity-analytics-metric-popover"
                          id="entity-analytics-metric-popover"
                          role="dialog"
                          aria-modal="false"
                          aria-labelledby="entity-analytics-metric-popover-title"
                          aria-describedby="entity-analytics-metric-help"
                        >
                          <div className="entity-analytics-metric-popover-header">
                            <strong id="entity-analytics-metric-popover-title">
                              Select metrics
                            </strong>
                            <span aria-live="polite">
                              {selectedChartMetrics.length} selected
                            </span>
                          </div>
                          <p id="entity-analytics-metric-help">
                            Choose at least one and no more than three metrics.
                          </p>
                          <div className="entity-analytics-metric-groups">
                            {chartMetricGroups.map((group) => (
                              <fieldset
                                className="entity-analytics-metric-group"
                                key={group.label}
                              >
                                <legend>{group.label}</legend>
                                <div className="entity-analytics-metric-options">
                                  {group.metrics.map((key) => {
                                    const isSelected = selectedChartMetrics.includes(key);
                                    const isOnlySelection =
                                      isSelected && selectedChartMetrics.length === 1;
                                    const isAtLimit =
                                      !isSelected &&
                                      selectedChartMetrics.length >= MAX_CHART_METRICS;
                                    const isDisabled = isOnlySelection || isAtLimit;

                                    return (
                                      <label
                                        className={`entity-analytics-metric-option${
                                          isDisabled
                                            ? " entity-analytics-metric-option--disabled"
                                            : ""
                                        }`}
                                        key={key}
                                        title={
                                          isOnlySelection
                                            ? "At least one metric is required"
                                            : isAtLimit
                                              ? "Maximum three metrics"
                                              : undefined
                                        }
                                      >
                                        <input
                                          type="checkbox"
                                          checked={isSelected}
                                          disabled={isDisabled}
                                          onChange={() => toggleChartMetric(key)}
                                          aria-describedby="entity-analytics-metric-help"
                                        />
                                        <span>{metricLabel(key)}</span>
                                      </label>
                                    );
                                  })}
                                </div>
                              </fieldset>
                            ))}
                          </div>
                        </div>
                      ) : null}
                    </div>
                    {canUseCumulative ? (
                      <div
                        className="entity-analytics-chart-mode"
                        role="group"
                        aria-labelledby="entity-analytics-chart-mode-label"
                      >
                        <span
                          id="entity-analytics-chart-mode-label"
                          className="entity-analytics-chart-control-label"
                        >
                          Display mode
                        </span>
                        <div className="entity-analytics-chart-selector">
                          {[
                            { value: "daily", label: "Daily" },
                            { value: "cumulative", label: "Cumulative" },
                          ].map((option) => (
                            <button
                              className={`entity-analytics-chart-option${
                                chartMode === option.value
                                  ? " entity-analytics-chart-option--active"
                                  : ""
                              }`}
                              type="button"
                              aria-pressed={chartMode === option.value}
                              onClick={() => setChartMode(option.value)}
                              key={option.value}
                            >
                              {option.label}
                            </button>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </div>
                  <div
                    className="entity-analytics-chart"
                    role="img"
                    aria-label={`Chart showing ${chartSelectionLabel} in ${chartModeLabel.toLowerCase()} mode`}
                  >
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart
                        data={chartRows}
                        margin={{ top: 14, right: 16, bottom: 4, left: 4 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" vertical={false} />
                        <XAxis dataKey="__dateLabel" minTickGap={24} />
                        {chartAxisGroups.map((axisGroup, axisIndex) => {
                          const axisMetric = selectedChartMetrics.find(
                            (key) => chartAxisGroup(key) === axisGroup
                          );
                          return (
                            <YAxis
                              key={axisGroup}
                              yAxisId={axisGroup}
                              orientation={axisIndex === 0 ? "left" : "right"}
                              width={68}
                              tickFormatter={(value) =>
                                formatMetricValue(axisMetric, value, true)
                              }
                            />
                          );
                        })}
                        <Tooltip
                          labelFormatter={(label) => `Date: ${label}`}
                          formatter={(value, seriesName, item) => {
                            const metricKey = selectedChartMetrics.find(
                              (key) => chartDataKey(key) === item?.dataKey
                            );
                            return [formatMetricValue(metricKey, value), seriesName];
                          }}
                        />
                        <Legend />
                        {selectedChartMetrics.map((metricKey, index) => (
                          <Line
                            type="monotone"
                            yAxisId={chartAxisGroup(metricKey)}
                            dataKey={chartDataKey(metricKey)}
                            name={`${metricLabel(metricKey)} · ${
                              metricKey === "video_count" &&
                              effectiveChartMode === "daily"
                                ? "Daily snapshot"
                                : chartModeLabel
                            }`}
                            stroke={CHART_COLORS[index % CHART_COLORS.length]}
                            strokeWidth={2.5}
                            dot={chartRows.length > 90 ? false : { r: 2 }}
                            activeDot={{ r: 5 }}
                            connectNulls={false}
                            key={metricKey}
                          />
                        ))}
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </section>
              ) : null}

              <section
                className="entity-analytics-section entity-analytics-overview"
                aria-labelledby="entity-analytics-overview-title"
              >
                <div className="entity-analytics-section-heading">
                  <div className="entity-analytics-section-copy">
                    <h3 id="entity-analytics-overview-title">Performance overview</h3>
                    <p>
                      {isLifetimeRange
                        ? "Summarizes all available data for this item."
                        : "Compared with the immediately preceding period of the same length."}
                      {" Attributed GMV and Video GMV are reported separately."}
                    </p>
                  </div>
                </div>
                {absoluteSummaryEntries.length ? (
                  <div className="entity-analytics-kpi-grid">
                    {absoluteSummaryEntries.map(([key, value]) => (
                      <MetricCard
                        key={key}
                        metricKey={key}
                        value={value}
                        previousValue={analytics.previousSummary[key]}
                        deltas={analytics.deltas}
                        headline={key === "attributed_gmv"}
                      />
                    ))}
                  </div>
                ) : null}
              </section>

              {efficiencySummaryEntries.length ? (
                <section
                  className="entity-analytics-section entity-analytics-efficiency"
                  aria-labelledby="entity-analytics-efficiency-title"
                >
                  <div className="entity-analytics-section-heading">
                    <div className="entity-analytics-section-copy">
                      <h3 id="entity-analytics-efficiency-title">
                        Rates and efficiency
                      </h3>
                      <p>Normalized metrics make performance comparisons more meaningful.</p>
                    </div>
                  </div>
                  <div className="entity-analytics-kpi-grid">
                    {efficiencySummaryEntries.map(([key, value]) => (
                      <MetricCard
                        key={key}
                        metricKey={key}
                        value={value}
                        previousValue={analytics.previousSummary[key]}
                        deltas={analytics.deltas}
                      />
                    ))}
                  </div>
                  {vtlIsZero ? (
                    <p className="entity-analytics-neutral-note">
                      A VTL of zero is treated as neutral because there is not enough
                      signal; it does not indicate a performance decline.
                    </p>
                  ) : null}
                </section>
              ) : null}

              {analytics.daily.length ? (
                <section
                  className="entity-analytics-section entity-analytics-daily"
                  aria-labelledby="entity-analytics-daily-title"
                >
                  <div className="entity-analytics-section-heading">
                    <div className="entity-analytics-section-copy">
                      <h3 id="entity-analytics-daily-title">Daily details</h3>
                      <p>All available metrics for each day in the selected period.</p>
                    </div>
                  </div>
                  <FullTable
                    rows={analytics.daily}
                    columns={dailyColumns}
                    label="Daily analytics table"
                  />
                </section>
              ) : null}

              {normalizedEntityType === "product" && analytics.topVideos.length ? (
                <section
                  className="entity-analytics-section entity-analytics-top-videos"
                  aria-labelledby="entity-analytics-top-videos-title"
                >
                  <div className="entity-analytics-section-heading">
                    <div className="entity-analytics-section-copy">
                      <h3 id="entity-analytics-top-videos-title">
                        Top videos for this product
                      </h3>
                      <p>Videos with the strongest contribution during the selected period.</p>
                    </div>
                  </div>
                  <FullTable
                    rows={analytics.topVideos}
                    columns={topVideoColumns}
                    label="Top videos for this product"
                  />
                </section>
              ) : null}

              <DataQuality quality={analytics.dataQuality} />
            </>
          ) : null}
        </main>
      </aside>
    </div>,
    document.body
  );
}
