import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  Check,
  Copy,
  ExternalLink,
  Flame,
  Plus,
  Radio,
  RefreshCw,
  Search,
  Settings2,
  ShoppingCart,
  Star,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { useAppContext } from "../../context/AppContext";
import { apiDelete, apiFetch, apiPost } from "../../hooks/useApi";
import { useMediaAssets } from "../../hooks/useMediaAssets";
import {
  TODAY_US_PERIOD,
  getPeriodDateRange,
  getReportingTodayDate,
} from "../../utils/datePeriods";
import MediaThumbnail from "../shared/MediaThumbnail";
import PeriodFilter from "../shared/PeriodFilter";
import ProductReferenceCell from "../shared/ProductReferenceCell";
import SearchableSelect from "../shared/SearchableSelect";
import { SortableHeader, TablePagination } from "../shared/TableControls";
import "../../styles/trending-view.css";

const VideoGrowthDrawer = React.lazy(() => import("../analytics/VideoGrowthDrawer"));

const GROUPS = ["ORCAS", "JAGUAR", "VIPER"];
const PAGE_SIZE_OPTIONS = [10, 20, 50];
const EMPTY_FORM = {
  group_name: "ORCAS",
  channel_handle: "",
  display_name: "",
  is_large: false,
  active: true,
};

function formatNumber(value) {
  const number = Number(value || 0);
  if (!Number.isFinite(number)) return "0";
  return number.toLocaleString("en-US");
}

function formatCompact(value) {
  const number = Number(value || 0);
  if (!Number.isFinite(number)) return "0";
  return new Intl.NumberFormat("en-US", {
    notation: number >= 10_000 ? "compact" : "standard",
    maximumFractionDigits: 1,
  }).format(number);
}

function formatPercent(value) {
  const number = Number(value || 0);
  if (!Number.isFinite(number)) return "0%";
  return `${(number * 100).toFixed(number >= 0.1 ? 1 : 2)}%`;
}

function formatDateTime(value) {
  if (!value) return "Never";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Never";
  return date.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function relativeAge(value) {
  if (!value) return "Unknown";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Unknown";
  const hours = Math.max(0, (Date.now() - date.getTime()) / 3_600_000);
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))}m`;
  if (hours < 24) return `${Math.round(hours)}h`;
  return `${Math.round(hours / 24)}d`;
}

function statusLabel(status) {
  const value = String(status || "idle").toLowerCase();
  if (value === "running") return "Scanning";
  if (value === "ready") return "Live";
  if (value === "captcha_detected") return "CAPTCHA";
  if (value === "failed") return "Needs attention";
  if (value === "disabled") return "Disabled";
  return "Standing by";
}

function productStatusLabel(status) {
  const value = String(status || "pending").toLowerCase();
  if (value === "captcha_detected") return "Lỗi Captcha";
  if (value === "not_found") return "No linked product";
  if (value === "failed") return "Retry pending";
  if (value === "ready") return "Product ready";
  return "Product pending";
}

function recommendationLabel(value) {
  if (value === "PUSH") return "Push";
  if (value === "WATCH") return "Watch";
  return "Track";
}

function historyHoursForPeriod(period) {
  if (period === TODAY_US_PERIOD) return 24;
  const days = Number(period);
  if (Number.isFinite(days) && days > 0 && days <= 90) return days * 24;
  return 0;
}

function buildFeedQuery({
  range,
  group,
  channel,
  sellingOnly,
  largeOnly,
  search,
  page,
  pageSize,
  sortState,
  rollingHours,
}) {
  const params = new URLSearchParams({
    start_date: range.startDate,
    end_date: range.endDate,
    group_name: group,
    selling_only: String(sellingOnly),
    large_only: String(largeOnly),
    page: String(page),
    page_size: String(pageSize),
    sort_by: sortState.key,
    sort_direction: sortState.direction,
  });
  if (rollingHours) params.set("window_hours", String(rollingHours));
  if (channel) params.set("channel", channel);
  if (search.trim()) params.set("search", search.trim());
  return params.toString();
}

function normalizeChannelHandle(value) {
  return String(value || "").trim().replace(/^@+/, "").toLowerCase();
}

function existingChannelMessage(handles) {
  const uniqueHandles = [];
  const seen = new Set();
  for (const value of handles) {
    const handle = String(value || "").trim().replace(/^@+/, "");
    const key = normalizeChannelHandle(handle);
    if (!handle || seen.has(key)) continue;
    seen.add(key);
    uniqueHandles.push(handle);
  }
  if (!uniqueHandles.length) return "Channel already exists.";
  if (uniqueHandles.length === 1) return `Channel @${uniqueHandles[0]} already exists.`;
  return `Channels ${uniqueHandles.map((handle) => `@${handle}`).join(", ")} already exist.`;
}

function parseBulkChannels(text, defaultGroup) {
  const output = [];
  const seen = new Set();
  for (const rawLine of String(text || "").split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    const parts = line.split(/[\t,;]/).map((part) => part.trim()).filter(Boolean);
    let group = defaultGroup;
    let handle = parts[0] || "";
    let isLarge = false;
    if (GROUPS.includes(String(parts[0] || "").toUpperCase())) {
      group = parts[0].toUpperCase();
      handle = parts[1] || "";
      isLarge = /^(large|big|1|true|\*)$/i.test(parts[2] || "");
    } else {
      isLarge = /^(large|big|1|true|\*)$/i.test(parts[1] || "");
    }
    handle = handle.replace(/^@+/, "");
    if (!/^[A-Za-z0-9._]{2,64}$/.test(handle)) continue;
    const key = normalizeChannelHandle(handle);
    if (seen.has(key)) continue;
    seen.add(key);
    output.push({
      group_name: group,
      channel_handle: handle,
      display_name: "",
      is_large: isLarge,
      active: true,
    });
  }
  return output;
}

function BotStatus({ bot }) {
  const status = String(bot?.status || "idle").toLowerCase();
  const progress = bot?.total
    ? Math.min(100, Math.round((Number(bot.processed || 0) / Number(bot.total)) * 100))
    : 0;
  return (
    <div className={`trending-bot-status trending-bot-status--${status}`}>
      <div className="trending-bot-status__icon">
        {status === "captcha_detected"
          ? <AlertTriangle size={18} />
          : <Radio size={18} />}
      </div>
      <div className="trending-bot-status__copy">
        <span>{statusLabel(status)}</span>
        <strong>
          {status === "running"
            ? `${formatNumber(bot.processed)} / ${formatNumber(bot.total)} channels`
            : `${formatNumber(bot?.scanned_24h)} scanned in 24h`}
        </strong>
      </div>
      {status === "running" ? (
        <span className="trending-bot-status__progress" aria-label={`${progress}% complete`}>
          <span style={{ width: `${progress}%` }} />
        </span>
      ) : null}
    </div>
  );
}

function MetricCard({ icon, label, value, detail, tone = "blue" }) {
  return (
    <article className={`trending-metric trending-metric--${tone}`}>
      <span className="trending-metric__icon">{icon}</span>
      <div>
        <span className="trending-metric__label">{label}</span>
        <strong>{value}</strong>
        <small>{detail}</small>
      </div>
    </article>
  );
}

function ChannelManager({
  channels,
  onClose,
  onReload,
  onScan,
}) {
  const [form, setForm] = useState(EMPTY_FORM);
  const [bulkText, setBulkText] = useState("");
  const [bulkGroup, setBulkGroup] = useState("ORCAS");
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [addError, setAddError] = useState("");
  const [bulkError, setBulkError] = useState("");

  const existingHandles = useMemo(() => new Set(
    channels.map((channel) => normalizeChannelHandle(channel.channel_handle)).filter(Boolean),
  ), [channels]);

  const filteredChannels = useMemo(() => {
    const query = filter.trim().toLowerCase();
    if (!query) return channels;
    return channels.filter((channel) => (
      `${channel.group_name} ${channel.channel_handle} ${channel.display_name || ""}`
        .toLowerCase()
        .includes(query)
    ));
  }, [channels, filter]);

  const saveChannel = async (event) => {
    event.preventDefault();
    const handle = String(form.channel_handle || "").trim().replace(/^@+/, "");
    setAddError("");
    setError("");
    setMessage("");
    if (existingHandles.has(normalizeChannelHandle(handle))) {
      setAddError(existingChannelMessage([handle]));
      return;
    }

    setBusy("add");
    try {
      await apiPost("/trending/channels", {
        ...form,
        channel_handle: handle,
      });
      setForm((current) => ({ ...EMPTY_FORM, group_name: current.group_name }));
      setMessage("Channel added to the bot queue.");
      await onReload();
    } catch (requestError) {
      setAddError(requestError.message || "Unable to add channel.");
    } finally {
      setBusy("");
    }
  };

  const importChannels = async () => {
    const items = parseBulkChannels(bulkText, bulkGroup);
    setBulkError("");
    setError("");
    setMessage("");
    if (!items.length) {
      setBulkError("No valid handles found. Use one handle per line.");
      return;
    }

    const duplicateHandles = items
      .filter((item) => existingHandles.has(normalizeChannelHandle(item.channel_handle)))
      .map((item) => item.channel_handle);
    if (duplicateHandles.length) {
      setBulkError(existingChannelMessage(duplicateHandles));
      return;
    }

    setBusy("bulk");
    try {
      await apiPost("/trending/channels/bulk", { items });
      setBulkText("");
      setMessage(`${items.length} channels imported.`);
      await onReload();
    } catch (requestError) {
      setBulkError(requestError.message || "Unable to import channels.");
    } finally {
      setBusy("");
    }
  };

  const toggleChannel = async (channel, field) => {
    setBusy(`channel-${channel.id}`);
    setError("");
    try {
      await apiFetch(`/trending/channels/${channel.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          group_name: channel.group_name,
          channel_handle: channel.channel_handle,
          display_name: channel.display_name || "",
          is_large: field === "is_large" ? !channel.is_large : channel.is_large,
          active: field === "active" ? !channel.active : channel.active,
        }),
        cacheTtlMs: 0,
      });
      await onReload();
    } catch (requestError) {
      setError(requestError.message || "Unable to update channel.");
    } finally {
      setBusy("");
    }
  };

  const deactivateChannel = async (channel) => {
    setBusy(`channel-${channel.id}`);
    setError("");
    try {
      await apiDelete(`/trending/channels/${channel.id}`);
      await onReload();
    } catch (requestError) {
      setError(requestError.message || "Unable to deactivate channel.");
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="trending-modal-backdrop" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <section className="trending-manager" role="dialog" aria-modal="true" aria-label="Manage trending channels">
        <header className="trending-manager__header">
          <div>
            <span className="trending-manager__eyebrow">Bot sources</span>
            <h2>Manage channels</h2>
            <p>Add, pause, label, or scan the channel list without changing code.</p>
          </div>
          <button type="button" className="trending-icon-button" onClick={onClose} aria-label="Close channel manager">
            <X size={20} />
          </button>
        </header>

        <div className="trending-manager__content">
          <aside className="trending-manager__forms">
            <form className="trending-manager__form" onSubmit={saveChannel}>
              <h3><Plus size={16} /> Add one channel</h3>
              <label>
                Group
                <select
                  className="select"
                  value={form.group_name}
                  onChange={(event) => setForm((current) => ({ ...current, group_name: event.target.value }))}
                >
                  {GROUPS.map((group) => <option key={group}>{group}</option>)}
                </select>
              </label>
              <label>
                TikTok handle
                <input
                  className="input"
                  value={form.channel_handle}
                  placeholder="@channel"
                  onChange={(event) => {
                    setForm((current) => ({ ...current, channel_handle: event.target.value }));
                    setAddError("");
                  }}
                  aria-invalid={Boolean(addError)}
                  aria-describedby={addError ? "trending-add-channel-error" : undefined}
                  required
                />
              </label>
              {addError ? (
                <div id="trending-add-channel-error" className="trending-manager__error" role="alert">
                  <AlertTriangle size={15} /> {addError}
                </div>
              ) : null}
              <label>
                Display name <span>(optional)</span>
                <input
                  className="input"
                  value={form.display_name}
                  placeholder="Friendly name"
                  onChange={(event) => setForm((current) => ({ ...current, display_name: event.target.value }))}
                />
              </label>
              <label className="trending-check">
                <input
                  type="checkbox"
                  checked={form.is_large}
                  onChange={(event) => setForm((current) => ({ ...current, is_large: event.target.checked }))}
                />
                Benchmark / large channel
              </label>
              <button className="btn btn-primary" type="submit" disabled={busy === "add"}>
                {busy === "add" ? <RefreshCw className="spin" size={16} /> : <Plus size={16} />}
                Add channel
              </button>
            </form>

            <div className="trending-manager__form">
              <h3><Upload size={16} /> Bulk import</h3>
              <label>
                Default group
                <select className="select" value={bulkGroup} onChange={(event) => setBulkGroup(event.target.value)}>
                  {GROUPS.map((group) => <option key={group}>{group}</option>)}
                </select>
              </label>
              <label>
                One handle per line
                <textarea
                  className="input trending-manager__textarea"
                  value={bulkText}
                  onChange={(event) => {
                    setBulkText(event.target.value);
                    setBulkError("");
                  }}
                  aria-invalid={Boolean(bulkError)}
                  aria-describedby={bulkError ? "trending-bulk-channel-error" : undefined}
                  placeholder={"channel_one\nJAGUAR,channel_two,large"}
                />
              </label>
              <small>Optional format: GROUP, handle, large</small>
              {bulkError ? (
                <div id="trending-bulk-channel-error" className="trending-manager__error" role="alert">
                  <AlertTriangle size={15} /> {bulkError}
                </div>
              ) : null}
              <button className="btn btn-primary" type="button" onClick={importChannels} disabled={busy === "bulk"}>
                {busy === "bulk" ? <RefreshCw className="spin" size={16} /> : <Upload size={16} />}
                Import list
              </button>
            </div>
            {message ? <div className="trending-manager__message" role="status"><Check size={15} /> {message}</div> : null}
            {error ? <div className="trending-manager__error" role="alert"><AlertTriangle size={15} /> {error}</div> : null}
          </aside>

          <div className="trending-manager__list">
            <div className="trending-manager__toolbar">
              <div className="trending-search">
                <Search size={16} />
                <input value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="Search channels..." />
              </div>
              <span>{filteredChannels.length} channels</span>
            </div>
            <div className="trending-manager__table-wrap">
              <table className="trending-manager__table">
                <thead>
                  <tr>
                    <th>Channel</th>
                    <th>Group</th>
                    <th>Type</th>
                    <th>Status</th>
                    <th>Last scan</th>
                    <th aria-label="Actions" />
                  </tr>
                </thead>
                <tbody>
                  {filteredChannels.map((channel) => (
                    <tr key={channel.id} className={!channel.active ? "is-inactive" : ""}>
                      <td>
                        <strong>@{channel.channel_handle}</strong>
                        {channel.last_error ? <small>{channel.last_error}</small> : null}
                      </td>
                      <td><span className={`trending-group trending-group--${channel.group_name.toLowerCase()}`}>{channel.group_name}</span></td>
                      <td>
                        <button
                          type="button"
                          className={`trending-small-toggle${channel.is_large ? " active" : ""}`}
                          onClick={() => toggleChannel(channel, "is_large")}
                          disabled={busy === `channel-${channel.id}`}
                        >
                          <Star size={13} fill={channel.is_large ? "currentColor" : "none"} />
                          {channel.is_large ? "Large" : "Standard"}
                        </button>
                      </td>
                      <td>
                        <button
                          type="button"
                          className={`trending-small-toggle${channel.active ? " active" : ""}`}
                          onClick={() => toggleChannel(channel, "active")}
                          disabled={busy === `channel-${channel.id}`}
                        >
                          {channel.active ? "Active" : "Paused"}
                        </button>
                      </td>
                      <td>
                        <span>{formatDateTime(channel.last_success_at)}</span>
                        <small>{channel.last_video_count || 0} videos · {channel.scan_status}</small>
                      </td>
                      <td>
                        <div className="trending-manager__actions">
                          <button
                            type="button"
                            className="trending-icon-button"
                            onClick={() => onScan([channel.id])}
                            title="Scan this channel"
                            disabled={!channel.active}
                          >
                            <RefreshCw size={15} />
                          </button>
                          <button
                            type="button"
                            className="trending-icon-button trending-icon-button--danger"
                            onClick={() => deactivateChannel(channel)}
                            title="Deactivate channel"
                            disabled={!channel.active}
                          >
                            <Trash2 size={15} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}

export default function TrendingViewTab() {
  const { dbStatus, authUser } = useAppContext();
  const isAdmin = authUser?.role === "admin";
  const dates = dbStatus?.dates || [];
  const [period, setPeriod] = useState(TODAY_US_PERIOD);
  const [customStartDate, setCustomStartDate] = useState("");
  const [customEndDate, setCustomEndDate] = useState("");
  const [group, setGroup] = useState("ALL");
  const [channel, setChannel] = useState("");
  const [sellingOnly, setSellingOnly] = useState(true);
  const [largeOnly, setLargeOnly] = useState(false);
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [data, setData] = useState(null);
  const [channels, setChannels] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [scanning, setScanning] = useState(false);
  const [managerOpen, setManagerOpen] = useState(false);
  const [growthVideo, setGrowthVideo] = useState(null);
  const [copiedVideoId, setCopiedVideoId] = useState("");
  const [sortState, setSortState] = useState({ key: "view_count", direction: "desc" });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const reportingToday = getReportingTodayDate();
  const rollingHours = period === TODAY_US_PERIOD ? 24 : null;
  const range = useMemo(
    () => (
      period === TODAY_US_PERIOD
        ? { startDate: reportingToday, endDate: reportingToday }
        : getPeriodDateRange(dates, period, customStartDate, customEndDate)
    ),
    [customEndDate, customStartDate, dates, period, reportingToday],
  );

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(search);
      setPage(1);
    }, 280);
    return () => window.clearTimeout(timer);
  }, [search]);

  const loadChannels = useCallback(async () => {
    const payload = await apiFetch("/trending/channels", { cacheTtlMs: 0, timeoutMs: 15_000 });
    setChannels(payload.channels || []);
  }, []);

  const loadFeed = useCallback(async ({ quiet = false } = {}) => {
    if (!range.startDate || !range.endDate) return;
    if (!quiet) setLoading(true);
    setError("");
    try {
      const query = buildFeedQuery({
        range,
        group,
        channel,
        sellingOnly,
        largeOnly,
        search: debouncedSearch,
        page,
        pageSize,
        sortState,
        rollingHours,
      });
      const payload = await apiFetch(`/trending/feed?${query}`, {
        cacheTtlMs: 0,
        timeoutMs: 30_000,
      });
      setData(payload);
      const responsePage = Number(payload.page || page);
      if (responsePage !== page) setPage(responsePage);
    } catch (requestError) {
      setError(requestError.message || "Unable to load Trending View.");
    } finally {
      if (!quiet) setLoading(false);
    }
  }, [channel, debouncedSearch, group, largeOnly, page, pageSize, range, rollingHours, sellingOnly, sortState]);

  useEffect(() => {
    loadChannels().catch((requestError) => setError(requestError.message || "Unable to load channels."));
  }, [loadChannels]);

  useEffect(() => {
    loadFeed();
  }, [loadFeed]);

  useEffect(() => {
    const interval = window.setInterval(() => loadFeed({ quiet: true }), data?.bot?.status === "running" ? 15_000 : 45_000);
    return () => window.clearInterval(interval);
  }, [data?.bot?.status, loadFeed]);

  const activeChannels = useMemo(() => channels.filter((item) => item.active), [channels]);
  const channelOptions = useMemo(() => [
    { value: "", label: "All channels" },
    ...activeChannels
      .filter((item) => group === "ALL" || item.group_name === group)
      .map((item) => ({
        value: item.channel_handle,
        label: `@${item.channel_handle}`,
        sub: `${item.group_name}${item.is_large ? " · Large" : ""}`,
      })),
  ], [activeChannels, group]);

  useEffect(() => {
    if (channel && !channelOptions.some((option) => option.value === channel)) setChannel("");
  }, [channel, channelOptions]);

  const videos = data?.videos || [];
  const totalRows = Number(data?.total || 0);
  const totalPages = Math.max(1, Number(data?.total_pages) || Math.ceil(totalRows / pageSize));
  const pageStart = Number(data?.page_start || (totalRows ? ((page - 1) * pageSize) + 1 : 0));
  const pageEnd = Number(data?.page_end || Math.min(page * pageSize, totalRows));

  const toggleSort = useCallback((sortKey) => {
    setSortState((current) => ({
      key: sortKey,
      direction: current.key === sortKey
        ? (current.direction === "desc" ? "asc" : "desc")
        : (["channel_handle", "product_name"].includes(sortKey) ? "asc" : "desc"),
    }));
    setPage(1);
  }, []);

  const changePostDateOrder = useCallback((event) => {
    const direction = event.target.value;
    if (!direction) return;
    setSortState({ key: "posted_at", direction });
    setPage(1);
  }, []);

  const changePageSize = useCallback((value) => {
    setPageSize(Number(value));
    setPage(1);
  }, []);

  const changePeriod = useCallback((value) => {
    setPeriod(value);
    setSortState({ key: "view_count", direction: "desc" });
    setPage(1);
  }, []);
  const fallbackMediaItems = useMemo(() => videos
    .flatMap((video) => {
      if (!video.thumbnail_url && video.user_name && video.shop_name) {
        return [{
          entity_type: "video",
          entity_id: video.video_id,
          user_name: video.user_name,
          shop_name: video.shop_name,
        }];
      }
      return [];
    })
    .slice(0, 100), [videos]);
  const {
    getAsset: getMediaAsset,
    loading: mediaLoading,
  } = useMediaAssets(fallbackMediaItems, { maxItems: 100 });

  const startScan = async (channelIds = []) => {
    setScanning(true);
    setError("");
    try {
      await apiPost("/trending/scan", {
        channel_ids: channelIds,
        scan_all: false,
      });
      await loadFeed({ quiet: true });
      window.setTimeout(() => loadFeed({ quiet: true }), 2500);
    } catch (requestError) {
      setError(requestError.message || "Unable to start channel scan.");
    } finally {
      setScanning(false);
    }
  };

  const copyVideoLink = async (video) => {
    const link = video.canonical_url || `https://www.tiktok.com/@${video.channel_handle}/video/${video.video_id}`;
    try {
      await navigator.clipboard.writeText(link);
      setCopiedVideoId(video.video_id);
      window.setTimeout(() => setCopiedVideoId(""), 1500);
    } catch {
      setError("Unable to copy the TikTok link.");
    }
  };

  const summary = data?.summary || {};
  const bot = data?.bot || {};

  return (
    <div className="trending-view">
      <header className="trending-hero">
        <div className="trending-hero__copy">
          <span className="trending-hero__eyebrow"><Flame size={15} /> Real-time discovery</span>
          <h1>Trending View</h1>
          <p>Hourly channel monitoring with rankings based on views gained in the selected period.</p>
        </div>
        <div className="trending-hero__actions">
          <BotStatus bot={bot} />
          {isAdmin ? (
            <>
              <button className="btn trending-secondary-button" type="button" onClick={() => setManagerOpen(true)}>
                <Settings2 size={16} />
                Manage channels
              </button>
              <button className="btn btn-primary" type="button" onClick={() => startScan()} disabled={scanning || bot.status === "running"}>
                <RefreshCw className={scanning || bot.status === "running" ? "spin" : ""} size={16} />
                {bot.status === "running" ? "Scanning" : "Scan next batch"}
              </button>
            </>
          ) : null}
        </div>
      </header>

      {bot.status === "captcha_detected" ? (
        <div className="trending-captcha-banner" role="alert">
          <AlertTriangle size={18} />
          <div>
            <strong>TikTok requested verification</strong>
            <span>The bot stopped immediately. Complete the CAPTCHA panel once; the queue will resume automatically.</span>
          </div>
        </div>
      ) : null}
      {error ? (
        <div className="trending-error-banner" role="alert">
          <AlertTriangle size={17} />
          <span>{error}</span>
          <button type="button" onClick={() => loadFeed()}>Retry</button>
        </div>
      ) : null}

      <section className="trending-metrics" aria-label="Trending summary">
        <MetricCard
          icon={<Bot size={20} />}
          label="Channels monitored"
          value={formatNumber(bot.active_channels || activeChannels.length)}
          detail={`${formatNumber(bot.scanned_24h)} scanned in 24h`}
          tone="blue"
        />
        <MetricCard
          icon={<Flame size={20} />}
          label="Selling videos"
          value={formatNumber(summary.selling_videos || 0)}
          detail={`${formatNumber(summary.videos || 0)} videos in this period`}
          tone="orange"
        />
        <MetricCard
          icon={<Activity size={20} />}
          label="Push candidates"
          value={formatNumber(summary.push || 0)}
          detail={`${formatNumber(summary.watch || 0)} more to watch`}
          tone="green"
        />
        <MetricCard
          icon={<ShoppingCart size={20} />}
          label="Items sold"
          value={summary.sold_data_available ? formatNumber(summary.total_sold || 0) : "—"}
          detail={summary.sold_data_available
            ? `${formatNumber(summary.sold_report_videos || 0)} videos with sales reports`
            : "Import a TikTok video report to track sold"}
          tone="orange"
        />
        <MetricCard
          icon={<Star size={20} />}
          label="Large-channel signals"
          value={formatNumber(summary.large_channel_videos || 0)}
          detail="Benchmark channels from your list"
          tone="purple"
        />
      </section>

      <section className="trending-filter-card">
        <div className="trending-filter-card__grid">
          <PeriodFilter
            value={period}
            onChange={changePeriod}
            dates={dates}
            customStartDate={customStartDate}
            customEndDate={customEndDate}
            onCustomStartDateChange={(value) => {
              setCustomStartDate(value);
              setPage(1);
            }}
            onCustomEndDateChange={(value) => {
              setCustomEndDate(value);
              setPage(1);
            }}
            includeTodayUS
            includeCurrentUSWeek
            allTimeLabel="All available"
            todayDateOverride={reportingToday}
            minWidth={190}
          />
          <div>
            <label className="label">Group</label>
            <select
              className="select"
              value={group}
              onChange={(event) => {
                setGroup(event.target.value);
                setPage(1);
              }}
            >
              <option value="ALL">All groups</option>
              {GROUPS.map((item) => <option key={item}>{item}</option>)}
            </select>
          </div>
          <div>
            <label className="label">Channel</label>
            <SearchableSelect
              value={channel}
              onChange={(value) => {
                setChannel(value);
                setPage(1);
              }}
              options={channelOptions}
              placeholder="All channels"
            />
          </div>
          <div>
            <label className="label" htmlFor="trending-post-date-order">Post date</label>
            <select
              id="trending-post-date-order"
              className="select"
              value={sortState.key === "posted_at" ? sortState.direction : ""}
              onChange={changePostDateOrder}
            >
              <option value="" disabled>Sorted by table column</option>
              <option value="desc">Newest to oldest</option>
              <option value="asc">Oldest to newest</option>
            </select>
          </div>
          <div>
            <label className="label">Search</label>
            <div className="trending-search trending-search--filter">
              <Search size={16} />
              <input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Title, video ID, product..."
              />
              {search ? (
                <button type="button" onClick={() => setSearch("")} aria-label="Clear search"><X size={14} /></button>
              ) : null}
            </div>
          </div>
        </div>
        <div className="trending-filter-card__toggles">
          <button
            type="button"
            className={`trending-filter-toggle${sellingOnly ? " active" : ""}`}
            onClick={() => {
              setSellingOnly((value) => !value);
              setPage(1);
            }}
          >
            <Check size={14} />
            Selling videos only
          </button>
          <button
            type="button"
            className={`trending-filter-toggle${largeOnly ? " active" : ""}`}
            onClick={() => {
              setLargeOnly((value) => !value);
              setPage(1);
            }}
          >
            <Star size={14} />
            Large channels only
          </button>
          <span className="trending-filter-card__range">
            {range.startDate} → {range.endDate}
          </span>
        </div>
      </section>

      <section className="trending-feed-card">
        <header className="trending-feed-card__header">
          <div>
            <span className="trending-feed-card__eyebrow">Ranked feed</span>
            <h2>Videos ranked by views</h2>
          </div>
          <div className="trending-feed-card__meta">
            <label className="trending-feed-card__page-control" htmlFor="trending-page-size">
              <span>Videos / page</span>
              <select
                id="trending-page-size"
                className="select trending-feed-card__page-size"
                value={pageSize}
                onChange={(event) => changePageSize(event.target.value)}
              >
                {PAGE_SIZE_OPTIONS.map((option) => (
                  <option key={option} value={option}>{option}</option>
                ))}
              </select>
            </label>
            <span className="trending-feed-card__count">{formatNumber(data?.total || 0)} results</span>
          </div>
        </header>

        <div className="trending-table-wrap">
          <table className="trending-table">
            <thead>
              <tr>
                <th className="trending-rank-column">#</th>
                <SortableHeader
                  className="trending-sortable-header"
                  sortKey="posted_at"
                  sortState={sortState}
                  onSort={toggleSort}
                >Video</SortableHeader>
                <SortableHeader
                  className="trending-sortable-header"
                  sortKey="product_name"
                  sortState={sortState}
                  onSort={toggleSort}
                >Product</SortableHeader>
                <SortableHeader
                  className="trending-sortable-header"
                  sortKey="channel_handle"
                  sortState={sortState}
                  onSort={toggleSort}
                >Channel</SortableHeader>
                <SortableHeader
                  className="trending-sortable-header"
                  sortKey="view_count"
                  sortState={sortState}
                  onSort={toggleSort}
                >Period views</SortableHeader>
                <SortableHeader
                  className="trending-sortable-header"
                  sortKey="view_velocity"
                  sortState={sortState}
                  onSort={toggleSort}
                >View growth</SortableHeader>
                <SortableHeader
                  className="trending-sortable-header"
                  sortKey="interaction_count"
                  sortState={sortState}
                  onSort={toggleSort}
                >Interactions</SortableHeader>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {loading ? Array.from({ length: 7 }, (_, index) => (
                <tr key={`skeleton-${index}`} className="trending-skeleton-row">
                  <td><span /></td>
                  <td><span /></td>
                  <td><span /></td>
                  <td><span /></td>
                  <td><span /></td>
                  <td><span /></td>
                  <td><span /></td>
                  <td><span /></td>
                </tr>
              )) : videos.length ? videos.map((video, index) => {
                const mediaIdentity = {
                  entity_type: "video",
                  entity_id: video.video_id,
                  user_name: video.user_name || "",
                  shop_name: video.shop_name || "",
                };
                const fallbackAsset = getMediaAsset(mediaIdentity);
                const mediaAsset = video.thumbnail_url ? {
                  ...mediaIdentity,
                  thumbnail_url: video.thumbnail_url,
                  canonical_url: video.canonical_url,
                  display_name: video.title,
                } : fallbackAsset;
                const canonicalUrl = video.canonical_url
                  || `https://www.tiktok.com/@${video.channel_handle}/video/${video.video_id}`;
                return (
                  <tr key={`${video.channel_id}-${video.video_id}`}>
                    <td className="trending-rank-column">
                      <span className={`trending-rank${pageStart + index <= 3 ? " trending-rank--top" : ""}`}
                      >{pageStart + index}</span>
                    </td>
                    <td>
                      <div className="trending-video-cell">
                        <MediaThumbnail
                          asset={mediaAsset}
                          entityType="video"
                          loading={!video.thumbnail_url && mediaLoading && !fallbackAsset}
                          canonicalUrl={canonicalUrl}
                          alt=""
                          previewLabel={video.title || `Video ${video.video_id}`}
                          sourceLabel="Open TikTok"
                          unavailableLabel="Thumbnail pending"
                        />
                        <div className="trending-video-cell__copy">
                          <strong>{video.title || video.product_name || `Video ${video.video_id}`}</strong>
                          <span>
                            {video.video_id}
                            <button type="button" onClick={() => copyVideoLink(video)} aria-label="Copy TikTok link" title="Copy TikTok link">
                              {copiedVideoId === video.video_id ? <Check size={13} /> : <Copy size={13} />}
                            </button>
                          </span>
                          <small>Posted {relativeAge(video.posted_at)} ago · {video.source}</small>
                        </div>
                      </div>
                    </td>
                    <td className="trending-product-cell">
                      {video.product_id || video.product_name ? (
                        <div className="trending-product-reference">
                          <ProductReferenceCell
                            product={video.product_name}
                            productId={video.product_id}
                            showThumbnail={false}
                          />
                          {!video.product_id ? (
                            <small>{productStatusLabel(video.product_status)}</small>
                          ) : null}
                        </div>
                      ) : (
                        <span
                          className={`trending-product-state trending-product-state--${String(video.product_status || "pending").toLowerCase()}`}
                        >
                          {productStatusLabel(video.product_status)}
                        </span>
                      )}
                    </td>
                    <td>
                      <div className="trending-channel-cell">
                        <strong>@{video.channel_handle}</strong>
                        <span className={`trending-group trending-group--${String(video.group_name || "").toLowerCase()}`}>
                          {video.group_name}
                        </span>
                        {video.is_large ? <small><Star size={11} fill="currentColor" /> Large channel</small> : null}
                      </div>
                    </td>
                    <td>
                      <strong className="trending-number">{formatCompact(video.view_count)}</strong>
                      <small>{formatCompact(video.total_view_count)} total views</small>
                    </td>
                    <td>
                      <strong className="trending-number trending-number--velocity">+{formatCompact(video.view_velocity)}/h</strong>
                      <small>{formatCompact(video.view_count)} gained in period</small>
                    </td>
                    <td>
                      <strong className="trending-number">{formatCompact(video.interaction_count)}</strong>
                      <small>{formatPercent(video.engagement_rate)} engagement</small>
                    </td>
                    <td>
                      <div className="trending-action-cell">
                        <button
                          type="button"
                          className="trending-growth-button"
                          onClick={() => setGrowthVideo(video)}
                          title="View hourly growth"
                        >
                          <Activity size={13} />
                          View growth
                        </button>
                        <a
                          className={`trending-recommendation trending-recommendation--${String(video.recommendation || "TRACK").toLowerCase()}`}
                        href={canonicalUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        referrerPolicy="no-referrer"
                      >
                        {recommendationLabel(video.recommendation)}
                          <ExternalLink size={13} />
                        </a>
                      </div>
                    </td>
                  </tr>
                );
              }) : (
                <tr>
                  <td colSpan={9}>
                    <div className="trending-empty">
                      <span><Radio size={26} /></span>
                      <h3>No videos in this time window yet</h3>
                      <p>
                        Today starts with live bot snapshots. Run the next safe batch or wait for the scheduled scan.
                      </p>
                      {isAdmin ? (
                        <button className="btn btn-primary" type="button" onClick={() => startScan()} disabled={scanning}>
                          <RefreshCw className={scanning ? "spin" : ""} size={16} />
                          Scan next batch
                        </button>
                      ) : null}
                    </div>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <TablePagination
          page={page}
          pageSize={pageSize}
          pageSizeOptions={PAGE_SIZE_OPTIONS}
          pageStart={pageStart}
          pageEnd={pageEnd}
          totalRows={totalRows}
          totalPages={totalPages}
          onPageChange={setPage}
          onPageSizeChange={changePageSize}
        />
      </section>

      {managerOpen && isAdmin ? (
        <ChannelManager
          channels={channels}
          onClose={() => setManagerOpen(false)}
          onReload={loadChannels}
          onScan={startScan}
        />
      ) : null}
      {growthVideo ? (
        <React.Suspense fallback={null}>
          <VideoGrowthDrawer
            video={growthVideo}
            initialHours={historyHoursForPeriod(period)}
            onClose={() => setGrowthVideo(null)}
          />
        </React.Suspense>
      ) : null}
    </div>
  );
}
