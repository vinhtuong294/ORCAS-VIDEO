import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Activity, AlertTriangle, ExternalLink, RefreshCw, X } from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { apiFetch } from "../../hooks/useApi";
import { formatReportingDateTime } from "../../utils/datePeriods";
import "../../styles/video-growth.css";

const RANGE_OPTIONS = [
  { value: 24, label: "Last 24 hours" },
  { value: 168, label: "Last 7 days" },
  { value: 336, label: "Last 14 days" },
  { value: 720, label: "Last 30 days" },
  { value: 0, label: "Full history" },
];

function number(value) {
  const parsed = Number(value ?? 0);
  return Number.isFinite(parsed) ? parsed : 0;
}

function formatNumber(value) {
  return number(value).toLocaleString("en-US");
}

function formatCompact(value) {
  const parsed = number(value);
  return new Intl.NumberFormat("en-US", {
    notation: Math.abs(parsed) >= 10000 ? "compact" : "standard",
    maximumFractionDigits: 1,
  }).format(parsed);
}

function formatSigned(value) {
  const parsed = number(value);
  if (parsed === 0) return "0";
  return (parsed > 0 ? "+" : "") + formatNumber(parsed);
}

function formatOptionalNumber(value) {
  return value == null ? "—" : formatNumber(value);
}

function formatOptionalSigned(value) {
  return value == null ? "—" : formatSigned(value);
}

function formatDateTime(value) {
  return formatReportingDateTime(value, "en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }) || "Not available";
}

function formatCalendarDay(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || ""));
  if (match) {
    const dateValue = new Date(Date.UTC(
      Number(match[1]),
      Number(match[2]) - 1,
      Number(match[3]),
      12,
    ));
    return new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
      timeZone: "UTC",
    }).format(dateValue);
  }
  return formatReportingDateTime(value, "en-US", { month: "short", day: "numeric" });
}

function formatAxisTime(value, bucketKind, day) {
  if (bucketKind === "day") return formatCalendarDay(day || value);
  return formatReportingDateTime(value, "en-US", { hour: "2-digit", minute: "2-digit" });
}

function coverageCopy(status, bucketKind) {
  const unit = bucketKind === "day" ? "daily" : "hourly";
  if (status === "complete") return { label: unit === "daily" ? "Daily coverage" : "Hourly coverage", tone: "good" };
  if (status === "partial") return { label: `Some ${unit} gaps`, tone: "warn" };
  if (status === "stale") return { label: "Data is delayed", tone: "warn" };
  if (status === "single_point") return { label: "Waiting for another snapshot", tone: "neutral" };
  return { label: "No snapshots in this range", tone: "neutral" };
}

function GrowthTooltip({ active, payload, bucketKind }) {
  if (!active || !payload?.length) return null;
  const point = payload[0]?.payload || {};
  return (
    <div className="video-growth-tooltip">
      <strong>{bucketKind === "day" ? formatCalendarDay(point.day) : formatDateTime(point.captured_at)}</strong>
      <span>Total views: {formatNumber(point.view_count)}</span>
      <span className={number(point.growth_from_start) < 0 ? "is-negative" : "is-positive"}>
        Growth from start: {formatSigned(point.growth_from_start)}
      </span>
      {point.is_period_start ? (
        <small>Period baseline</small>
      ) : point.interval_hours ? (
        <small>Measured after {number(point.interval_hours).toFixed(1)}h</small>
      ) : null}
    </div>
  );
}

function SummaryCard({ label, value, detail, tone = "" }) {
  return (
    <article className={"video-growth-stat" + (tone ? " video-growth-stat--" + tone : "")}>
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{detail}</small>
    </article>
  );
}

export default function VideoGrowthDrawer({ video, onClose, initialHours = 168 }) {
  const [hours, setHours] = useState(() => {
    const requestedHours = Number(initialHours);
    return RANGE_OPTIONS.some((option) => option.value === requestedHours)
      ? requestedHours
      : 168;
  });
  const [payload, setPayload] = useState(null);
  const [status, setStatus] = useState("loading");
  const [error, setError] = useState("");
  const [refreshToken, setRefreshToken] = useState(0);
  const dialogRef = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({
      hours: String(hours),
      channel_id: String(video.channel_id),
    });
    setStatus("loading");
    setError("");
    apiFetch(
      "/trending/videos/" + encodeURIComponent(video.video_id) + "/history?" + params,
      {
        cacheTtlMs: 0,
        timeoutMs: 25000,
        signal: controller.signal,
      },
    )
      .then((response) => {
        if (controller.signal.aborted) return;
        setPayload(response);
        setStatus("success");
      })
      .catch((requestError) => {
        if (controller.signal.aborted) return;
        setError(requestError.message || "Unable to load video history.");
        setStatus("error");
      });
    return () => controller.abort();
  }, [hours, refreshToken, video.channel_id, video.video_id]);

  useEffect(() => {
    const interval = window.setInterval(
      () => setRefreshToken((current) => current + 1),
      60000,
    );
    return () => window.clearInterval(interval);
  }, []);

  useEffect(() => {
    dialogRef.current?.focus();
    const handleKeyDown = (event) => {
      if (event.key === "Escape") onClose?.();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  const bucketKind = payload?.range?.bucket
    || ((!hours || hours > 48) ? "day" : "hour");
  const points = useMemo(() => {
    const rawPoints = payload?.points || [];
    const summary = payload?.summary || {};
    const startViews = number(summary.start_views ?? rawPoints[0]?.view_count);
    const normalized = rawPoints.map((point) => {
      const hasViews = point.view_count != null;
      return {
        ...point,
        growth_from_start: !hasViews
          ? null
          : point.growth_from_start == null
            ? number(point.view_count) - startViews
            : number(point.growth_from_start),
      };
    });
    const startObservedAt = summary.start_observed_at;
    if (
      bucketKind === "hour"
      &&
      startObservedAt
      && normalized.length
      && normalized[0]?.captured_at !== startObservedAt
    ) {
      normalized.unshift({
        captured_at: startObservedAt,
        view_count: startViews,
        growth_from_start: 0,
        interval_hours: null,
        is_period_start: true,
      });
    } else {
      const firstObservedIndex = normalized.findIndex(
        (point) => !point.is_missing && point.view_count != null,
      );
      if (firstObservedIndex >= 0) {
        normalized[firstObservedIndex] = {
          ...normalized[firstObservedIndex],
          is_period_start: true,
        };
      }
    }
    return normalized.map((point) => ({
      ...point,
      axisLabel: formatAxisTime(point.captured_at, bucketKind, point.day),
    }));
  }, [bucketKind, payload]);
  const summary = payload?.summary || {};
  const quality = payload?.data_quality || {};
  const coverage = coverageCopy(quality.status, bucketKind);
  const hasObservedPoints = points.some(
    (point) => !point.is_missing && point.view_count != null,
  );
  const observedPointCount = bucketKind === "day"
    ? quality.daily_points ?? quality.point_count
    : quality.hourly_points ?? quality.point_count;
  const title = payload?.video?.title || video.title || "Video " + video.video_id;
  const canonicalUrl = payload?.video?.canonical_url
    || video.canonical_url
    || "https://www.tiktok.com/@" + video.channel_handle + "/video/" + video.video_id;

  if (typeof document === "undefined") return null;

  return createPortal(
    <div
      className="video-growth-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose?.();
      }}
    >
      <aside
        className="video-growth-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="video-growth-title"
        ref={dialogRef}
        tabIndex="-1"
      >
        <header className="video-growth-header">
          <div>
            <span className="video-growth-eyebrow">
              <Activity size={15} /> {bucketKind === "day" ? "Daily" : "Hourly"} video growth - US, GMT-7
            </span>
            <h2 id="video-growth-title">{title}</h2>
            <p>
              @{payload?.video?.channel_handle || video.channel_handle} ? {video.video_id}
            </p>
          </div>
          <div className="video-growth-header__actions">
            <a
              href={canonicalUrl}
              target="_blank"
              rel="noopener noreferrer"
              referrerPolicy="no-referrer"
              title="Open TikTok"
            >
              TikTok <ExternalLink size={14} />
            </a>
            <button type="button" onClick={onClose} aria-label="Close video growth">
              <X size={20} />
            </button>
          </div>
        </header>

        <div className="video-growth-toolbar">
          <label>
            <span>Time range</span>
            <select value={hours} onChange={(event) => setHours(Number(event.target.value))}>
              {RANGE_OPTIONS.map((option) => (
                <option value={option.value} key={option.value}>{option.label}</option>
              ))}
            </select>
          </label>
          <span className={"video-growth-coverage video-growth-coverage--" + coverage.tone}>
            {coverage.label}
          </span>
          <button
            className="video-growth-refresh"
            type="button"
            onClick={() => setRefreshToken((current) => current + 1)}
            disabled={status === "loading"}
          >
            <RefreshCw size={14} className={status === "loading" ? "spin" : ""} />
            Refresh
          </button>
        </div>

        <main className="video-growth-content">
          {status === "loading" ? (
            <div className="video-growth-state" role="status">
              <RefreshCw className="spin" size={24} />
              Loading {bucketKind === "day" ? "daily" : "hourly"} snapshots…
            </div>
          ) : null}
          {status === "error" ? (
            <div className="video-growth-state video-growth-state--error" role="alert">
              <AlertTriangle size={24} />
              <strong>Unable to load growth history</strong>
              <span>{error}</span>
              <button type="button" onClick={() => setRefreshToken((current) => current + 1)}>
                Try again
              </button>
            </div>
          ) : null}

          {status === "success" ? (
            <>
              <section className="video-growth-stats" aria-label="Video growth summary">
                <SummaryCard
                  label="Start views"
                  value={formatNumber(summary.start_views)}
                  detail={"Baseline observed " + formatDateTime(summary.start_observed_at)}
                />
                <SummaryCard
                  label="Current views"
                  value={formatNumber(summary.end_views ?? summary.current_views)}
                  detail={"Last observed " + formatDateTime(summary.end_observed_at ?? summary.last_observed_at)}
                />
                <SummaryCard
                  label="View growth"
                  value={formatSigned(summary.net_view_change)}
                  detail={
                    formatNumber(summary.start_views)
                    + " → "
                    + formatNumber(summary.end_views ?? summary.current_views)
                  }
                  tone={number(summary.net_view_change) < 0 ? "negative" : "positive"}
                />
                <SummaryCard
                  label={bucketKind === "day" ? "Daily points" : "Hourly points"}
                  value={formatNumber(observedPointCount)}
                  detail={
                    bucketKind === "day"
                      ? formatNumber(observedPointCount)
                        + " observed / "
                        + formatNumber(quality.calendar_points ?? points.length)
                        + " calendar days"
                      : formatNumber(quality.raw_snapshots) + " raw snapshots"
                  }
                />
              </section>

              {hasObservedPoints ? (
                <>
                  <section className="video-growth-chart-card">
                    <div className="video-growth-section-heading">
                      <div>
                        <h3>Growth over time</h3>
                        <p>One continuous total-view line. Growth is ending views minus starting views.</p>
                      </div>
                      <div className="video-growth-legend-note">
                        <span><i className="is-line" /> Total views</span>
                        <span>
                          {formatNumber(summary.start_views)}
                          {" → "}
                          {formatNumber(summary.end_views ?? summary.current_views)}
                        </span>
                      </div>
                    </div>
                    <div className="video-growth-chart" role="img" aria-label="Total views from period start to period end">
                      <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={points} margin={{ top: 12, right: 20, left: 2, bottom: 4 }}>
                          <CartesianGrid strokeDasharray="3 3" vertical={false} />
                          <XAxis dataKey="axisLabel" minTickGap={24} />
                          <YAxis
                            tickFormatter={formatCompact}
                            width={58}
                            domain={["auto", "auto"]}
                          />
                          <Tooltip content={<GrowthTooltip bucketKind={bucketKind} />} />
                          <Line
                            type="monotone"
                            dataKey="view_count"
                            name="Total views"
                            stroke="#60a5fa"
                            strokeWidth={2.5}
                            dot={points.length > 72 ? false : { r: 2 }}
                            activeDot={{ r: 5 }}
                            connectNulls={false}
                            isAnimationActive={false}
                          />
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  </section>

                  <section className="video-growth-quality">
                    <div>
                      <span>Period baseline</span>
                      <strong>{formatDateTime(summary.start_observed_at ?? summary.first_observed_at)}</strong>
                    </div>
                    <div>
                      <span>Average interval</span>
                      <strong>{quality.average_interval_hours == null ? "?" : quality.average_interval_hours + "h"}</strong>
                    </div>
                    <div>
                      <span>Largest gap</span>
                      <strong>{quality.max_gap_hours == null ? "?" : quality.max_gap_hours + "h"}</strong>
                    </div>
                    <div>
                      <span>Freshness</span>
                      <strong>{quality.freshness_minutes == null ? "?" : quality.freshness_minutes + "m ago"}</strong>
                    </div>
                  </section>

                  <section className="video-growth-observations">
                    <div className="video-growth-section-heading">
                      <div>
                        <h3>Latest observations</h3>
                        <p>
                          {bucketKind === "day"
                            ? "One latest snapshot is retained for each US calendar day (GMT-7). Missing days stay empty."
                            : "One latest snapshot is retained for each US hour (GMT-7)."}
                        </p>
                      </div>
                    </div>
                    <div className="video-growth-table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>{bucketKind === "day" ? "Calendar day" : "Observed at"} (US, GMT-7)</th>
                            <th>Total views</th>
                            <th>Growth from start</th>
                            <th>{bucketKind === "day" ? "Snapshot gap" : "Interval"}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {[...points].reverse().slice(0, 12).map((point) => (
                            <tr key={point.day || point.hour || point.captured_at}>
                              <td>
                                {bucketKind === "day"
                                  ? formatCalendarDay(point.day)
                                  : formatDateTime(point.captured_at)}
                              </td>
                              <td>{formatOptionalNumber(point.view_count)}</td>
                              <td className={
                                point.growth_from_start == null
                                  ? ""
                                  : number(point.growth_from_start) < 0
                                    ? "is-negative"
                                    : "is-positive"
                              }>
                                {formatOptionalSigned(point.growth_from_start)}
                              </td>
                              <td>
                                {point.interval_hours
                                  ? number(point.interval_hours).toFixed(1) + "h"
                                  : "—"}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </section>
                </>
              ) : (
                <div className="video-growth-state">
                  <Activity size={25} />
                  <strong>No snapshots in this range</strong>
                  <span>Choose a longer range or wait for the next scheduled channel scan.</span>
                </div>
              )}
            </>
          ) : null}
        </main>
      </aside>
    </div>,
    document.body,
  );
}
