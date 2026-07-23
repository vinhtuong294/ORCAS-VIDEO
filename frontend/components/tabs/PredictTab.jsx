import React, { useMemo, useState, useEffect } from "react";
import { useAppContext } from "../../context/AppContext";
import { useAiPartner } from "../../context/AiPartnerContext";
import { apiFetch } from "../../hooks/useApi";
import { useTableView } from "../../hooks/useTableView";
import { useMediaAssets } from "../../hooks/useMediaAssets";
import { SortableHeader, TablePagination } from "../shared/TableControls";
import MediaThumbnail from "../shared/MediaThumbnail";
import MultiSelectDropdown from "../shared/MultiSelectDropdown";
import SearchableSelect from "../shared/SearchableSelect";
import PeriodFilter from "../shared/PeriodFilter";
import { ExternalLink } from "lucide-react";
import { getPeriodDateRange } from "../../utils/datePeriods";
import {
  getDecisionUI,
  getConfidenceUI,
  getBottleneckUI,
  fmtPct,
} from "../../utils/formatters";
import { UI_COLORS } from "../../utils/semanticColors";

const PUSH_LIKE = ["CONTINUE_UP_VIDEO", "PUSH_NO_UPLOAD", "TEST_BY_MAX_VIEW"];

function normalizeFilterValue(value) {
  return String(value ?? "").trim().toLowerCase();
}

function uniqueSorted(values, getLabel) {
  return [...new Set(values.filter(Boolean))]
    .sort((a, b) => getLabel(a).localeCompare(getLabel(b), "vi"));
}

function buildSearchText(row) {
  return [
    row.product,
    row.product_id,
    row.reason,
  ].join(" ");
}

function latestDateFrom(values = []) {
  return values.filter(Boolean).sort().at(-1) || "";
}

export default function PredictTab() {
  const {
    dashboardUserFilter, setDashboardUserFilter,
    predictShopFilter, setPredictShopFilter,
    predictDecisionFilter, setPredictDecisionFilter,
    sortedShops, creators, dbStatus, authUser,
  } = useAppContext();
  const isAdmin = authUser?.role === "admin";
  const sellerOptions = [...new Set(sortedShops.map((shop) => shop.user_name).filter(Boolean))].sort();
  const { analyzeTrend } = useAiPartner();
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [creator, setCreator] = useState("");
  const [showOnlyPush, setShowOnlyPush] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [confidenceFilter, setConfidenceFilter] = useState("");
  const [bottleneckFilter, setBottleneckFilter] = useState("");
  const [period, setPeriod] = useState("ALL");
  const [customRange, setCustomRange] = useState({ startDate: "", endDate: "" });
  const [snapshotStatus, setSnapshotStatus] = useState({ updating: false, status: "ready", generatedAt: null, error: "" });
  const [reloadKey, setReloadKey] = useState(0);
  const latestDataDate = useMemo(
    () => latestDateFrom(results.map((row) => row.last_report_date)) || latestDateFrom(dbStatus?.dates || []),
    [dbStatus?.dates, results]
  );
  const periodRange = useMemo(
    () => getPeriodDateRange(dbStatus?.dates || [], period, customRange.startDate, customRange.endDate),
    [customRange.endDate, customRange.startDate, dbStatus?.dates, period]
  );
  const queryStartDate = period === "ALL" ? "" : periodRange.startDate;
  const queryEndDate = period === "ALL" ? "" : periodRange.endDate;

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    let refreshTimer = null;
    setLoading(true);
    setLoadError("");
    const params = new URLSearchParams();
    if (creator && creator !== "ALL") params.set("creator_name", creator);
    if (dashboardUserFilter.length > 0) params.set("user_name", dashboardUserFilter.join(","));
    if (predictShopFilter && predictShopFilter !== "ALL") params.set("shop_name", predictShopFilter);
    if (queryStartDate) params.set("start_date", queryStartDate);
    if (queryEndDate) params.set("end_date", queryEndDate);
    const query = params.toString() ? `?${params.toString()}` : "";

    apiFetch(`/predict/by-creator${query}`, { signal: controller.signal, timeoutMs: 15_000, cacheTtlMs: 0 })
      .then((data) => {
        if (!cancelled) {
          const nextResults = data.results || [];
          setResults(nextResults);
          setSnapshotStatus({
            updating: Boolean(data.updating),
            status: data.status || "ready",
            generatedAt: data.generated_at || null,
            error: data.error || "",
          });
          if (data.error && nextResults.length === 0) {
            setLoadError(data.error);
          }
          if (data.updating) {
            refreshTimer = window.setTimeout(() => setReloadKey((value) => value + 1), 5_000);
          }
        }
      })
      .catch((error) => {
        if (!cancelled && error?.name !== "AbortError") {
          setResults([]);
          setLoadError(error?.message || "Unable to load predict data.");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      if (refreshTimer) window.clearTimeout(refreshTimer);
      controller.abort();
    };
  }, [creator, dashboardUserFilter, predictShopFilter, queryEndDate, queryStartDate, reloadKey]);

  const searchText = normalizeFilterValue(searchQuery);

  const decisionOptions = useMemo(
    () => uniqueSorted(results.map((row) => row.final_decision), (value) => getDecisionUI(value).text),
    [results]
  );

  const confidenceOptions = useMemo(
    () => uniqueSorted(results.map((row) => row.confidence), (value) => getConfidenceUI(value).text),
    [results]
  );

  const bottleneckOptions = useMemo(
    () => uniqueSorted(results.map((row) => row.bottleneck_stage), (value) => getBottleneckUI(value).text),
    [results]
  );

  const shopOptions = useMemo(
    () => [
      { value: "", label: "All shops" },
      ...sortedShops.map((shop) => ({
        value: shop.shop_name,
        label: shop.shop_name,
        sub: shop.user_name,
      })),
    ],
    [sortedShops]
  );

  const channelOptions = useMemo(
    () => [
      { value: "", label: "All channels" },
      ...creators.map((item) => ({ value: item, label: item })),
    ],
    [creators]
  );

  const filtered = useMemo(
    () => results
      .filter((r) => !showOnlyPush || PUSH_LIKE.includes(r.final_decision))
      .filter((r) => !predictDecisionFilter || r.final_decision === predictDecisionFilter)
      .filter((r) => !confidenceFilter || r.confidence === confidenceFilter)
      .filter((r) => !bottleneckFilter || r.bottleneck_stage === bottleneckFilter)
      .filter((r) => dashboardUserFilter.length === 0 || dashboardUserFilter.includes(r.user_name))
      .filter((r) => !predictShopFilter || predictShopFilter === "ALL" || r.shop_name === predictShopFilter)
      .filter((r) => !searchText || normalizeFilterValue(buildSearchText(r)).includes(searchText)),
    [bottleneckFilter, confidenceFilter, dashboardUserFilter, predictDecisionFilter, predictShopFilter, results, searchText, showOnlyPush]
  );

  const sortAccessors = useMemo(() => ({
    user_name: "user_name",
    shop_name: "shop_name",
    creator_name: "creator_name",
    product: "product",
    score: (row) => row.score ?? row.avg_prob_push ?? 0,
    confidence: (row) => getConfidenceUI(row.confidence).text,
    ctr: "ctr",
    ctor: "ctor",
    avg_vv: "avg_vv",
    total_videos: "total_videos",
    total_items_sold: "total_items_sold",
    days_observed: "days_observed",
    bottleneck_stage: (row) => getBottleneckUI(row.bottleneck_stage).text,
  }), []);

  const table = useTableView(filtered, {
    defaultPageSize: 25,
    sortAccessors,
    sortCycle: "tri-state",
    resetKey: `predict-${creator}-${periodRange.startDate}-${periodRange.endDate}-${showOnlyPush}-${predictDecisionFilter}-${confidenceFilter}-${bottleneckFilter}-${dashboardUserFilter.join("|")}-${predictShopFilter}-${searchText}-${filtered.length}`,
  });
  const productMediaItems = useMemo(
    () => table.pageRows.map((row) => ({
      entity_type: "product",
      entity_id: row.product_id,
      user_name: row.user_name,
      shop_name: row.shop_name,
    })),
    [table.pageRows]
  );
  const {
    getAsset: getProductMedia,
    loading: productMediaLoading,
  } = useMediaAssets(productMediaItems);

  const hasTableFilters = Boolean(
    searchText ||
    showOnlyPush ||
    predictDecisionFilter ||
    confidenceFilter ||
    bottleneckFilter ||
    dashboardUserFilter.length > 0 ||
    (predictShopFilter && predictShopFilter !== "ALL") ||
    (creator && creator !== "ALL") ||
    period !== "ALL" ||
    Boolean(customRange.startDate || customRange.endDate)
  );
  const resetTableFilters = () => {
    setSearchQuery("");
    setDashboardUserFilter([]);
    setPredictShopFilter("");
    setCreator("");
    setShowOnlyPush(false);
    setPredictDecisionFilter("");
    setConfidenceFilter("");
    setBottleneckFilter("");
    setPeriod("ALL");
    setCustomRange({ startDate: "", endDate: "" });
  };
  const COLS = 14;

  return (
    <>
      <div className="predict-toolbar">
        <div className="predict-toolbar-header">
          <div>
            <h2 className="predict-toolbar-title">Predict</h2>
            <div className="predict-toolbar-meta">
              {latestDataDate ? `Latest data: ${latestDataDate}` : "Latest data: -"}
              {!loading && ` · ${results.length.toLocaleString()} products`}
              {snapshotStatus.updating && " · Updating predictions..."}
              {snapshotStatus.error && " · Last refresh failed"}
            </div>
          </div>
        </div>

        <div className="predict-primary-filters">
          <div className="predict-search-field">
            <label className="label">Search</label>
            <input
              type="text"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              className="input predict-search-input"
              placeholder="Product, product ID, reason..."
            />
          </div>
          {isAdmin && (
            <MultiSelectDropdown
              label="Seller"
              options={sellerOptions}
              value={dashboardUserFilter}
              onChange={setDashboardUserFilter}
              placeholder="All sellers"
              minWidth={0}
              style={{ width: "100%", minWidth: 0 }}
            />
          )}
          <div className="predict-filter-control">
            <label className="label">Shop</label>
            <SearchableSelect
              value={predictShopFilter}
              onChange={setPredictShopFilter}
              placeholder="All shops"
              options={shopOptions}
            />
          </div>
          <div className="predict-filter-control">
            <label className="label">Channel</label>
            <SearchableSelect
              value={creator}
              onChange={setCreator}
              placeholder="All channels"
              options={channelOptions}
            />
          </div>
          <PeriodFilter
            label="Period (US, GMT-7)"
            value={period}
            onChange={setPeriod}
            dates={dbStatus?.dates || []}
            customStartDate={customRange.startDate}
            customEndDate={customRange.endDate}
            onCustomStartDateChange={(startDate) => setCustomRange((previous) => ({ ...previous, startDate }))}
            onCustomEndDateChange={(endDate) => setCustomRange((previous) => ({ ...previous, endDate }))}
            includeCurrentUSWeek
            minWidth={0}
          />
        </div>

        <div className="predict-filter-controls">
          <div className="predict-filter-control">
            <label className="label">Recommend</label>
            <select
              value={predictDecisionFilter}
              onChange={(event) => setPredictDecisionFilter(event.target.value)}
              className="select predict-filter-select"
            >
              <option value="">All recommends</option>
              {decisionOptions.map((decision) => (
                <option key={decision} value={decision}>
                  {getDecisionUI(decision).text}
                </option>
              ))}
            </select>
          </div>

          <div className="predict-filter-control">
            <label className="label">Confidence</label>
            <select
              value={confidenceFilter}
              onChange={(event) => setConfidenceFilter(event.target.value)}
              className="select predict-filter-select"
            >
              <option value="">All confidence</option>
              {confidenceOptions.map((confidence) => (
                <option key={confidence} value={confidence}>
                  {getConfidenceUI(confidence).text}
                </option>
              ))}
            </select>
          </div>

          <div className="predict-filter-control">
            <label className="label">Bottleneck</label>
            <select
              value={bottleneckFilter}
              onChange={(event) => setBottleneckFilter(event.target.value)}
              className="select predict-filter-select"
            >
              <option value="">All bottlenecks</option>
              {bottleneckOptions.map((bottleneck) => (
                <option key={bottleneck} value={bottleneck}>
                  {getBottleneckUI(bottleneck).text}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            className={`predict-filter-chip ${showOnlyPush ? "active" : ""}`}
            onClick={() => setShowOnlyPush((value) => !value)}
            aria-pressed={showOnlyPush}
          >
            Push only
          </button>

          <button
            type="button"
            className="predict-reset-button"
            onClick={resetTableFilters}
            disabled={!hasTableFilters}
          >
            Reset
          </button>

          <div className="predict-filter-count">
            {loading ? "Loading..." : `${filtered.length.toLocaleString()} / ${results.length.toLocaleString()} products`}
          </div>
        </div>
      </div>

      <div className="table-container">
        <div style={{ overflowX: "auto" }}>
          <table style={{ tableLayout: "fixed", width: "100%", minWidth: 1484 }} className="predict-table">
            <colgroup>
              <col style={{ width: 100 }} />
              <col style={{ width: 92 }} />
              <col style={{ width: 130 }} />
              <col style={{ width: 320 }} />
              <col style={{ width: 72 }} />
              <col style={{ width: 78 }} />
              <col style={{ width: 68 }} />
              <col style={{ width: 70 }} />
              <col style={{ width: 86 }} />
              <col style={{ width: 58 }} />
              <col style={{ width: 60 }} />
              <col style={{ width: 62 }} />
              <col style={{ width: 160 }} />
              <col />
            </colgroup>
            <thead>
              <tr>
                <SortableHeader sortKey="user_name" sortState={table.sortState} onSort={table.toggleSort}>Seller</SortableHeader>
                <SortableHeader sortKey="shop_name" sortState={table.sortState} onSort={table.toggleSort}>Shop</SortableHeader>
                <SortableHeader sortKey="creator_name" sortState={table.sortState} onSort={table.toggleSort}>Account</SortableHeader>
                <SortableHeader sortKey="product" sortState={table.sortState} onSort={table.toggleSort}>Product</SortableHeader>
                <SortableHeader sortKey="score" sortState={table.sortState} onSort={table.toggleSort}>Score</SortableHeader>
                <SortableHeader sortKey="confidence" sortState={table.sortState} onSort={table.toggleSort}>Conf.</SortableHeader>
                <SortableHeader sortKey="ctr" sortState={table.sortState} onSort={table.toggleSort}>CTR</SortableHeader>
                <SortableHeader sortKey="ctor" sortState={table.sortState} onSort={table.toggleSort}>CTOR</SortableHeader>
                <SortableHeader sortKey="avg_vv" sortState={table.sortState} onSort={table.toggleSort}>Avg VV</SortableHeader>
                <SortableHeader sortKey="total_videos" sortState={table.sortState} onSort={table.toggleSort}>Vids</SortableHeader>
                <SortableHeader sortKey="total_items_sold" sortState={table.sortState} onSort={table.toggleSort}>Sold</SortableHeader>
                <SortableHeader sortKey="days_observed" sortState={table.sortState} onSort={table.toggleSort}>Days</SortableHeader>
                <th className="th predict-decision-header">Recommend</th>
                <SortableHeader sortKey="bottleneck_stage" sortState={table.sortState} onSort={table.toggleSort}>Bottleneck / Reason</SortableHeader>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={COLS} className="td text-center text-muted">Loading...</td></tr>
              ) : loadError ? (
                <tr>
                  <td colSpan={COLS} className="td text-center" style={{ color: UI_COLORS.urgent }}>
                    {loadError}{" "}
                    <button type="button" className="btn" onClick={() => setReloadKey((value) => value + 1)}>Retry</button>
                  </td>
                </tr>
              ) : snapshotStatus.updating && table.totalRows === 0 ? (
                <tr><td colSpan={COLS} className="td text-center text-muted">Predictions are updating...</td></tr>
              ) : table.totalRows === 0 ? (
                <tr><td colSpan={COLS} className="td text-center text-muted">No data</td></tr>
              ) : (
                table.pageRows.map((r, i) => {
                  const ui = getDecisionUI(r.final_decision, r.bottleneck_stage);
                  const conf = getConfidenceUI(r.confidence);
                  const bn = getBottleneckUI(r.bottleneck_stage);
                  const score = r.score ?? r.avg_prob_push ?? 0;
                  const mediaIdentity = {
                    entity_type: "product",
                    entity_id: r.product_id,
                    user_name: r.user_name,
                    shop_name: r.shop_name,
                  };
                  const mediaAsset = getProductMedia(mediaIdentity);
                  return (
                    <tr key={`${r.product_id || r.product}-${r.creator_name}-${i}`} className="tr-hover">
                      <td className="td font-bold text-primary">{r.user_name}</td>
                      <td className="td text-muted">{r.shop_name}</td>
                      <td className="td" style={{ fontWeight: 700 }}>{r.creator_name}</td>
                      <td className="td predict-product-cell" title={r.product_id ? `product_id: ${r.product_id}` : ""}>
                        <div className="media-identity-cell media-identity-cell--product">
                          <MediaThumbnail
                            asset={mediaAsset}
                            entityType="product"
                            loading={productMediaLoading && !mediaAsset}
                            alt=""
                            previewLabel={r.product}
                            sourceLabel="Open product"
                            unavailableLabel="No catalog image"
                          />
                          <div className="media-identity-cell__body">
                            <span className="predict-product-name media-identity-cell__title">{r.product}</span>
                            <div className="media-identity-cell__meta">
                              {r.product_id && (
                                mediaAsset?.canonical_url ? (
                                  <a
                                    className="media-identity-cell__source"
                                    href={mediaAsset.canonical_url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    referrerPolicy="no-referrer"
                                    title="Open product page"
                                  >
                                    {r.product_id}
                                    <ExternalLink size={11} strokeWidth={2} aria-hidden="true" />
                                  </a>
                                ) : (
                                  <span className="media-identity-cell__id">{r.product_id}</span>
                                )
                              )}
                              <button
                                type="button"
                                className="media-identity-cell__action"
                                onClick={() => analyzeTrend({ product: r.product, product_id: r.product_id, shop_name: r.shop_name, user_name: r.user_name })}
                                title="Analyze product trend"
                              >
                                AI
                              </button>
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="td" style={{ color: score >= 0.25 ? UI_COLORS.success : UI_COLORS.neutral, fontWeight: 700 }}>
                        {(score * 100).toFixed(1)}%
                      </td>
                      <td className="td" style={{ color: conf.color, fontWeight: 700, fontSize: 11 }}>{conf.text}</td>
                      <td className="td">{fmtPct(r.ctr)}</td>
                      <td className="td">{fmtPct(r.ctor)}</td>
                      <td className="td">{(r.avg_vv ?? 0).toLocaleString()}</td>
                      <td className="td">{r.total_videos}</td>
                      <td className="td">{r.total_items_sold}</td>
                      <td className="td">{r.days_observed}d</td>
                      <td className="td predict-decision-cell">
                        <span className={`decision-badge predict-decision-badge ${ui.className}`}>{ui.text}</span>
                      </td>
                      <td className="td predict-reason-cell">
                        <span style={{ color: bn.color, fontWeight: 700, fontSize: 11, marginRight: 6, whiteSpace: "nowrap" }}>
                          {bn.text}
                        </span>
                        <span className="text-muted predict-reason-text" style={{ fontSize: 12 }}>{r.reason}</span>
                        {r.last_report_date && (
                          <span className="predict-report-date">
                            Updated: {r.last_report_date}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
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
