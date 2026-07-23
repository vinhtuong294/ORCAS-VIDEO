import React, { useEffect, useMemo, useState } from "react";
import { useAppContext } from "../../context/AppContext";
import { apiDownload, apiFetch } from "../../hooks/useApi";
import { useTableView } from "../../hooks/useTableView";
import { useMediaAssets } from "../../hooks/useMediaAssets";
import { useVideoPrefetch } from "../../hooks/useVideoPrefetch";
import { USERS } from "../../utils/constants";
import { getPeriodDateRange } from "../../utils/datePeriods";
import MultiSelectDropdown from "../shared/MultiSelectDropdown";
import PeriodFilter from "../shared/PeriodFilter";
import SearchableSelect from "../shared/SearchableSelect";
import { SortableHeader, TablePagination } from "../shared/TableControls";
import { UI_COLORS } from "../../utils/semanticColors";
import MediaThumbnail from "../shared/MediaThumbnail";
import { ExternalLink } from "lucide-react";

const numberFmt = new Intl.NumberFormat("en-US");
const moneyFmt = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const percentFmt = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

function formatNumber(value) {
  return numberFmt.format(Number(value || 0));
}

function formatMoney(value) {
  return moneyFmt.format(Number(value || 0));
}

function formatPercent(value) {
  if (value === null || value === undefined || value === "") return "-";
  return `${percentFmt.format(Number(value || 0) * 100)}%`;
}

function formatDelta(delta, formatter = formatNumber) {
  if (!delta || delta.change_pct === null || delta.change_pct === undefined) return "";
  const sign = Number(delta.change_pct) > 0 ? "+" : "";
  return `${sign}${formatPercent(delta.change_pct)} vs prev`;
}

function deltaTone(delta) {
  if (!delta || delta.change_pct === null || delta.change_pct === undefined) return UI_COLORS.neutral;
  return Number(delta.change_pct) >= 0 ? UI_COLORS.success : UI_COLORS.warning;
}

function buildQuery({ startDate, endDate, sellers, shop, creator }) {
  const params = new URLSearchParams();
  if (startDate) params.set("start_date", startDate);
  if (endDate) params.set("end_date", endDate);
  if (sellers.length) params.set("user_name", sellers.join(","));
  if (shop && shop !== "ALL") params.set("shop_name", shop);
  if (creator && creator !== "ALL") params.set("creator_name", creator);
  const query = params.toString();
  return query ? `?${query}` : "";
}

export default function ReportTab() {
  const { authUser, dbStatus, sortedShops, creators, availableMonths } = useAppContext();
  const isAdmin = authUser?.role === "admin";
  const [period, setPeriod] = useState("7");
  const [customRange, setCustomRange] = useState({ startDate: "", endDate: "" });
  const [sellers, setSellers] = useState([]);
  const [shop, setShop] = useState("ALL");
  const [creator, setCreator] = useState("ALL");
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");

  const dates = dbStatus?.dates || [];
  const { startDate, endDate } = useMemo(
    () => getPeriodDateRange(dates, period, customRange.startDate, customRange.endDate),
    [dates, period, customRange]
  );
  const query = useMemo(
    () => buildQuery({ startDate, endDate, sellers, shop, creator }),
    [startDate, endDate, sellers, shop, creator]
  );

  useEffect(() => {
    setLoading(true);
    setError("");
    apiFetch(`/reports/summary${query}`)
      .then((data) => setReport(data))
      .catch((err) => {
        setReport(null);
        setError(err.message || "Could not load report.");
      })
      .finally(() => setLoading(false));
  }, [query]);

  const handleExport = async () => {
    setExporting(true);
    setError("");
    try {
      const { blob, filename } = await apiDownload(`/reports/export${query}`, "orcas_report.xlsx");
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message || "Could not export report.");
    } finally {
      setExporting(false);
    }
  };

  const summary = report?.summary || {};
  const deltas = report?.deltas || {};
  const daily = report?.daily || [];
  const sellersRows = report?.sellers || [];
  const topProducts = report?.top_products || [];
  const topVideos = report?.top_videos || [];

  if (!dbStatus) return <p className="text-muted">Loading...</p>;

  return (
    <div className="report-page">
      <div className="card mb-20 sticky-filter-card report-filter-card">
        <div className="report-toolbar">
          <PeriodFilter
            label="Period (US, GMT-7)"
            value={period}
            onChange={setPeriod}
            dates={dbStatus?.dates || []}
            availableMonths={availableMonths}
            customStartDate={customRange.startDate}
            customEndDate={customRange.endDate}
            onCustomStartDateChange={(startDate) => setCustomRange((prev) => ({ ...prev, startDate }))}
            onCustomEndDateChange={(endDate) => setCustomRange((prev) => ({ ...prev, endDate }))}
            includeCurrentUSWeek
            minWidth={170}
          />
          {isAdmin && (
            <MultiSelectDropdown
              label="Filter Sellers"
              options={USERS}
              value={sellers}
              onChange={setSellers}
              placeholder="All sellers"
            />
          )}
          <div style={{ minWidth: 220, flex: 1 }}>
            <label className="label">Shop</label>
            <SearchableSelect
              value={shop}
              onChange={setShop}
              placeholder="All shops"
              options={[
                { value: "ALL", label: "All shops" },
                ...sortedShops.map((item) => ({ value: item.shop_name, label: `${item.shop_name} - ${item.user_name}` })),
              ]}
            />
          </div>
          <div style={{ minWidth: 220, flex: 1 }}>
            <label className="label">Account</label>
            <SearchableSelect
              value={creator}
              onChange={setCreator}
              placeholder="All accounts"
              options={[
                { value: "ALL", label: "All accounts" },
                ...creators.map((item) => ({ value: item, label: item })),
              ]}
            />
          </div>
          {isAdmin && (
            <button onClick={handleExport} disabled={exporting || loading} className="btn btn-primary report-export-btn">
              {exporting ? "Exporting..." : "Export Excel"}
            </button>
          )}
        </div>
        <div className="report-period-text">
          {summary.start_date && summary.end_date ? `${summary.start_date} to ${summary.end_date}` : "All available dates"}
        </div>
        {error && <div className="report-error">{error}</div>}
      </div>

      <div className="report-kpi-grid">
        <ReportKpi label="Videos Posted" value={formatNumber(summary.videos_posted)} accent={UI_COLORS.primary} delta={deltas.videos_posted} />
        <ReportKpi label="Conversion Rate" value={formatPercent(summary.conversion_rate)} accent={UI_COLORS.infoAlt} delta={deltas.conversion_rate} />
        <ReportKpi label="Total Orders" value={formatNumber(summary.total_orders)} accent={UI_COLORS.orders} delta={deltas.total_orders} />
        <ReportKpi label="Total Views" value={formatNumber(summary.total_views)} accent={UI_COLORS.purple} delta={deltas.total_views} />
        <ReportKpi label="Attributed GMV" value={formatMoney(summary.attributed_gmv)} accent={UI_COLORS.money} delta={deltas.attributed_gmv} />
      </div>

      <div className={`report-grid${isAdmin ? "" : " report-grid-single"}`}>
        <ReportTable
          title="Daily Summary"
          loading={loading}
          emptyText="No daily data."
          columns={[
            ["report_date", "Date"],
            ["videos_posted", "Videos"],
            ["active_creators", "Accounts"],
            ["active_shops", "Shops"],
            ["total_views", "Views"],
            ["total_orders", "Orders"],
            ["total_items_sold", "Sold"],
            ["conversion_rate", "CR"],
            ["attributed_gmv", "GMV"],
            ["avg_ctr", "CTR"],
            ["avg_vfr", "VFR"],
            ["avg_ctor", "CTOR"],
          ]}
          rows={daily}
        />
        {isAdmin && (
          <ReportTable
            title="Seller Summary"
            loading={loading}
            emptyText="No seller data."
            columns={[
              ["seller", "Seller"],
              ["active_shops", "Shops"],
              ["active_creators", "Accounts"],
              ["videos_posted", "Videos"],
              ["total_views", "Views"],
              ["total_orders", "Orders"],
              ["total_items_sold", "Sold"],
              ["conversion_rate", "CR"],
            ]}
            rows={sellersRows}
          />
        )}
      </div>

      <ReportTable
        title="Top Products"
        mediaType="product"
        loading={loading}
        emptyText="No product data."
        columns={[
          ["seller", "Seller"],
          ["shop_name", "Shop"],
          ["creator_name", "Account"],
          ["product", "Product"],
          ["video_count", "Videos"],
          ["total_views", "Views"],
          ["total_orders", "Orders"],
          ["total_items_sold", "Sold"],
          ["conversion_rate", "CR"],
          ["attributed_gmv", "GMV"],
          ["avg_ctr", "CTR"],
          ["avg_vfr", "VFR"],
          ["avg_ctor", "CTOR"],
        ]}
        rows={topProducts}
      />
      <ReportTable
        title="Top Videos"
        mediaType="video"
        loading={loading}
        emptyText="No video data."
        columns={[
          ["video_id", "Video ID"],
          ["seller", "Seller"],
          ["shop_name", "Shop"],
          ["creator_name", "Account"],
          ["product", "Product"],
          ["post_date", "Post Date"],
          ["latest_report_date", "Latest"],
          ["total_views", "Views"],
          ["total_orders", "Orders"],
          ["total_items_sold", "Sold"],
          ["conversion_rate", "CR"],
          ["avg_ctr", "CTR"],
          ["avg_vfr", "VFR"],
          ["avg_ctor", "CTOR"],
        ]}
        rows={topVideos}
      />
    </div>
  );
}

function ReportKpi({ label, value, accent, delta }) {
  const deltaText = formatDelta(delta);
  return (
    <div className="card report-kpi-card">
      <div style={{ color: accent }} className="report-kpi-value">{value}</div>
      <div className="report-kpi-label">{label}</div>
      {deltaText && (
        <div className="report-kpi-delta" style={{ color: deltaTone(delta) }}>
          {deltaText}
        </div>
      )}
    </div>
  );
}

function ReportTable({ title, columns, rows, loading, emptyText, mediaType = "" }) {
  const sortAccessors = useMemo(
    () => Object.fromEntries(
      columns
        .filter(([key]) => isSortableMetricKey(key))
        .map(([key]) => [key, key])
    ),
    [columns]
  );
  const table = useTableView(rows, {
    defaultPageSize: 10,
    sortAccessors,
    resetKey: `${title}-${rows.length}`,
  });
  const mediaItems = useMemo(
    () => mediaType
      ? table.pageRows.map((row) => ({
          entity_type: mediaType,
          entity_id: mediaType === "video" ? row.video_id : row.product_id,
          user_name: row.seller,
          shop_name: row.shop_name,
        }))
      : [],
    [mediaType, table.pageRows]
  );
  const { getAsset: getMediaAsset, loading: mediaLoading } = useMediaAssets(mediaItems, {
    enabled: Boolean(mediaType),
  });
  const videoPrefetchAssets = useMemo(
    () => mediaType === "video"
      ? mediaItems.map((item) => getMediaAsset(item)).filter(Boolean)
      : [],
    [getMediaAsset, mediaItems, mediaType]
  );
  useVideoPrefetch(videoPrefetchAssets, { enabled: mediaType === "video" });

  return (
    <div className="table-container report-table">
      <div className="grid-title">{title}</div>
      <div className="report-table-scroll">
        <table>
          <thead>
            <tr>
              {columns.map(([key, label]) => (
                isSortableMetricKey(key) ? (
                  <SortableHeader
                    key={key}
                    sortKey={key}
                    sortState={table.sortState}
                    onSort={table.toggleSort}
                  >
                    {label}
                  </SortableHeader>
                ) : (
                  <th key={key} className="th">{label}</th>
                )
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td className="td text-center text-muted" colSpan={columns.length}>Loading...</td></tr>
            ) : rows.length === 0 ? (
              <tr><td className="td text-center text-muted" colSpan={columns.length}>{emptyText}</td></tr>
            ) : (
              table.pageRows.map((row, index) => {
                const mediaIdentity = mediaType ? {
                  entity_type: mediaType,
                  entity_id: mediaType === "video" ? row.video_id : row.product_id,
                  user_name: row.seller,
                  shop_name: row.shop_name,
                } : null;
                const mediaAsset = mediaIdentity ? getMediaAsset(mediaIdentity) : null;

                return (
                  <tr key={`${mediaType || title}-${row.video_id || row.product_id || index}`} className="tr-hover">
                    {columns.map(([key]) => {
                      if (mediaType === "product" && key === "product") {
                        return (
                          <td key={key} className="td report-media-cell">
                            <div className="media-identity-cell media-identity-cell--product">
                              <MediaThumbnail
                                asset={mediaAsset}
                                entityType="product"
                                loading={mediaLoading && !mediaAsset}
                                alt=""
                                previewLabel={row.product}
                                sourceLabel="Open product"
                                unavailableLabel="No catalog image"
                              />
                              <div className="media-identity-cell__body">
                                <span className="media-identity-cell__title">{row.product}</span>
                                {row.product_id && (
                                  mediaAsset?.canonical_url ? (
                                    <a
                                      className="media-identity-cell__source"
                                      href={mediaAsset.canonical_url}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      referrerPolicy="no-referrer"
                                      title="Open product page"
                                    >
                                      {row.product_id}
                                      <ExternalLink size={11} strokeWidth={2} aria-hidden="true" />
                                    </a>
                                  ) : (
                                    <span className="media-identity-cell__id">{row.product_id}</span>
                                  )
                                )}
                              </div>
                            </div>
                          </td>
                        );
                      }

                      if (mediaType === "video" && key === "video_id") {
                        return (
                          <td key={key} className="td report-media-cell report-media-cell--video">
                            <div className="media-identity-cell media-identity-cell--video">
                              <MediaThumbnail
                                asset={mediaAsset}
                                entityType="video"
                                loading={mediaLoading && !mediaAsset}
                                alt=""
                                previewLabel={row.video_info || `Video ${row.video_id}`}
                                sourceLabel="Open TikTok"
                              />
                              <div className="media-identity-cell__body">
                                <span className="media-identity-cell__title media-identity-cell__title--id">{row.video_id}</span>
                                {mediaAsset?.canonical_url && (
                                  <a
                                    className="media-identity-cell__source"
                                    href={mediaAsset.canonical_url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    referrerPolicy="no-referrer"
                                  >
                                    Open TikTok
                                    <ExternalLink size={12} strokeWidth={2} aria-hidden="true" />
                                  </a>
                                )}
                              </div>
                            </div>
                          </td>
                        );
                      }

                      return <td key={key} className="td">{formatCell(row[key], key)}</td>;
                    })}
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
  );
}

function formatCell(value, key) {
  if (value === null || value === undefined || value === "") return "-";
  if (isRateKey(key)) return formatPercent(value);
  if (key.includes("gmv")) return formatMoney(value);
  if (
    key.includes("total_") ||
    key.includes("videos") ||
    key.includes("active_") ||
    key === "video_count"
  ) {
    return formatNumber(value);
  }
  return value;
}

function isRateKey(key) {
  return [
    "conversion_rate",
    "avg_ctr",
    "avg_vfr",
    "avg_ctor",
    "click_through_rate",
    "video_finish_rate",
    "click_to_order_rate",
  ].includes(key);
}

function isSortableMetricKey(key) {
  return (
    isRateKey(key) ||
    key.includes("gmv") ||
    key.includes("total_") ||
    key.includes("videos") ||
    key.includes("active_") ||
    key === "video_count"
  );
}
