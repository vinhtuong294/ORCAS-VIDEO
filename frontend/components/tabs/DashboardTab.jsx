import React, { useState, useEffect, useMemo, useRef } from "react";
import {
  ResponsiveContainer,
  ComposedChart,
  BarChart as ReBarChart,
  Bar as ReBar,
  Line as ReLine,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend as RechartsLegend,
} from "recharts";
import { useAppContext } from "../../context/AppContext";
import { useAiPartner } from "../../context/AiPartnerContext";
import { apiFetch } from "../../hooks/useApi";
import { useMediaAssets } from "../../hooks/useMediaAssets";
import { filterDatesByPeriod, getDashboardYesterdayDate } from "../../utils/datePeriods";
import { getDecisionUI } from "../../utils/formatters";
import { UI_COLORS, UI_RGBA } from "../../utils/semanticColors";
import MediaThumbnail from "../shared/MediaThumbnail";

const DECISION_COLORS = {
  CONTINUE_UP_VIDEO:       UI_COLORS.success,
  ITERATE_MORE_VIDEO:      UI_COLORS.info,
  PENDING:                 UI_COLORS.neutral,
  STOP_UP_VIDEO:           UI_COLORS.urgent,
  WARNING_UNDER_UPLOADED:  UI_COLORS.warning,
  TEST_BY_MAX_VIEW:        UI_COLORS.purple,
  PUSH_NO_UPLOAD:          UI_COLORS.warning,
  ORGANIC_ORDERS:          UI_COLORS.orders,
  STOPPED_PUSHING:         "#8a94a8",
};

const fmt = (d) => (d ? d.slice(5) : ""); // "YYYY-MM-DD" → "MM-DD"

export default function DashboardTab() {
  const {
    dbStatus, shops,
    authUser,
    pendingAiQuestion, setPendingAiQuestion,
    setActiveTab, setPredictDecisionFilter,
    setAlertView,
  } = useAppContext();
  const { analyze: aiAnalyze, ask: aiAsk, setOpen: setAiOpen } = useAiPartner();
  const [alertSummary, setAlertSummary] = useState(null);
  const [predictResults, setPredictResults] = useState([]);
  const [loadingPredict, setLoadingPredict] = useState(false);
  const [aiDaily, setAiDaily] = useState(null);
  const [insightPeriod, setInsightPeriod] = useState("weekly"); // 'daily' | 'weekly'
  const [dashboardErrors, setDashboardErrors] = useState({});
  const [reloadKey, setReloadKey] = useState(0);
  const [dashboardYesterday, setDashboardYesterday] = useState(() => getDashboardYesterdayDate());

  useEffect(() => {
    const intervalId = window.setInterval(() => {
      setDashboardYesterday(getDashboardYesterdayDate());
    }, 60_000);
    return () => window.clearInterval(intervalId);
  }, []);

  useEffect(() => {
    if (!dbStatus) return;
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => {
      setLoadingPredict(true);
      setDashboardErrors((current) => ({ ...current, predict: "" }));
      apiFetch("/predict/by-creator", { signal: controller.signal, timeoutMs: 15_000, cacheTtlMs: 0 })
        .then((d) => {
          setPredictResults(d.results || []);
          if (d.error) {
            setDashboardErrors((current) => ({ ...current, predict: d.error }));
          }
        })
        .catch((error) => {
          if (error?.name !== "AbortError") {
            setDashboardErrors((current) => ({ ...current, predict: error?.message || "Predict unavailable" }));
          }
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoadingPredict(false);
        });
    }, 250);

    return () => {
      window.clearTimeout(timeoutId);
      controller.abort();
    };
  }, [dbStatus, reloadKey]);

  // AI tự chọn các điểm nổi bật (cao + thấp, shop + người) — đổi theo Daily/Weekly.
  useEffect(() => {
    if (!dbStatus) return;
    const controller = new AbortController();
    setAiDaily(null);
    const timeoutId = window.setTimeout(() => {
      setDashboardErrors((current) => ({ ...current, ai: "" }));
      apiFetch(`/ai/insights/daily?period=${insightPeriod}`, { signal: controller.signal, timeoutMs: 20_000 })
        .then((d) => setAiDaily(d))
        .catch((error) => {
          if (error?.name !== "AbortError") {
            setDashboardErrors((current) => ({ ...current, ai: error?.message || "AI insights unavailable" }));
          }
        });
    }, 1200);

    return () => {
      window.clearTimeout(timeoutId);
      controller.abort();
    };
  }, [dbStatus, insightPeriod, reloadKey]);

  // Tóm tắt cảnh báo (thống kê thuần) để hiện trên dashboard; chi tiết xem ở tab Alerts.
  useEffect(() => {
    if (!dbStatus || authUser?.role === "lead") {
      setAlertSummary(null);
      return;
    }
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => {
      setDashboardErrors((current) => ({ ...current, alerts: "" }));
      apiFetch("/alerts", { signal: controller.signal, timeoutMs: 15_000 })
        .then((d) => setAlertSummary(d?.summary || null))
        .catch((error) => {
          if (error?.name !== "AbortError") {
            setDashboardErrors((current) => ({ ...current, alerts: error?.message || "Alerts unavailable" }));
          }
        });
    }, 800);

    return () => {
      window.clearTimeout(timeoutId);
      controller.abort();
    };
  }, [authUser?.role, dbStatus, reloadKey]);

  // Analyze 1 insight -> đẩy sang AI Partner popup (giữ chung lịch sử chat).
  const analyzeInsight = (insight) => aiAnalyze(insight);

  // Câu hỏi chuyển từ tab khác -> mở popup AI Partner và hỏi.
  useEffect(() => {
    if (!pendingAiQuestion) return;
    setAiOpen(true);
    aiAsk(pendingAiQuestion);
    setPendingAiQuestion("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingAiQuestion]);

  // ── Derived from dbStatus (safe with fallbacks) ────────────────────────────
  const allDates   = dbStatus?.dates || [];
  const last7Dates = useMemo(() => filterDatesByPeriod(allDates, "7"), [allDates]);
  const creators   = dbStatus?.creators || [];
  const statusRows = dbStatus?.status_rows || creators;
  const info       = dbStatus?.creators_info || {};

  const activeShops  = shops.filter((s) => (s.status || "active") === "active").length;
  const sellers      = [...new Set(shops.map((s) => s.user_name))].sort();
  const activeAccounts = useMemo(() => new Set(
    statusRows
      .filter((rowKey) => (
        (info[rowKey]?.creator_status || "active") === "active" &&
        (info[rowKey]?.shop_status || "active") === "active"
      ))
      .map((rowKey) => info[rowKey]?.creator_name || rowKey)
  ).size, [statusRows, info]);
  const yesterdayTotals = useMemo(() => {
    let videos = 0;
    let orders = 0;
    let hasData = false;

    statusRows.forEach((rowKey) => {
      const cell = dbStatus?.matrix?.ALL?.[rowKey]?.[dashboardYesterday];
      if (!cell?.imported) return;
      hasData = true;
      videos += Number(cell.vids || 0);
      orders += Number(cell.orders || 0);
    });

    return { videos, orders, hasData };
  }, [dashboardYesterday, statusRows, dbStatus]);
  const yesterdayLabel = fmt(dashboardYesterday);

  // ── Upload coverage ────────────────────────────────────────────────────────
  const coverageRows = useMemo(() => {
    if (authUser?.role === "admin") {
      return sellers.map((seller) => ({ key: `seller:${seller}`, label: seller, seller }));
    }

    return [...shops]
      .sort((a, b) => a.shop_name.localeCompare(b.shop_name))
      .map((shop) => ({
        key: `shop:${shop.shop_name}`,
        label: shop.shop_name,
        shop: shop.shop_name,
      }));
  }, [authUser?.role, sellers, shops]);

  const coverageMap = useMemo(() => {
    const map = {};
    coverageRows.forEach((row) => {
      map[row.key] = {};
      last7Dates.forEach((d) => {
        map[row.key][d] = statusRows.some((c) => {
          if (row.seller && info[c]?.seller !== row.seller) return false;
          if (row.shop && info[c]?.shop !== row.shop) return false;
          return dbStatus?.matrix?.ALL?.[c]?.[d]?.imported;
        });
      });
    });
    return map;
  }, [coverageRows, last7Dates, statusRows, info, dbStatus]);

  const coveragePct = (rowKey) => {
    if (!last7Dates.length) return 0;
    const ok = last7Dates.filter((d) => coverageMap[rowKey]?.[d]).length;
    return Math.round((ok / last7Dates.length) * 100);
  };

  // ── Daily totals ───────────────────────────────────────────────────────────
  const dailyTotals = useMemo(() =>
    last7Dates.map((d) => {
      let vids = 0, orders = 0, hasData = false;
      statusRows.forEach((c) => {
        const cell = dbStatus?.matrix?.ALL?.[c]?.[d];
        if (cell?.imported) { hasData = true; vids += cell.vids || 0; orders += cell.orders || 0; }
      });
      return { date: d, vids, orders, hasData };
    }),
    [last7Dates, statusRows, dbStatus]
  );

  const maxVids   = Math.max(...dailyTotals.map((d) => d.vids),   1);
  const maxOrders = Math.max(...dailyTotals.map((d) => d.orders), 1);
  const dailyChartData = useMemo(
    () => dailyTotals.map(({ date, vids, orders, hasData }) => ({
      name: fmt(date),
      videos: vids,
      orders,
      hasData,
    })),
    [dailyTotals]
  );

  // ── Predict summary ────────────────────────────────────────────────────────
  const decisionCounts = useMemo(() => {
    const m = {};
    predictResults.forEach((r) => { m[r.final_decision] = (m[r.final_decision] || 0) + 1; });
    return m;
  }, [predictResults]);

  const DECISION_ORDER = [
    "CONTINUE_UP_VIDEO", "PUSH_NO_UPLOAD", "ITERATE_MORE_VIDEO", "PENDING",
    "STOP_UP_VIDEO", "WARNING_UNDER_UPLOADED", "TEST_BY_MAX_VIEW",
    "ORGANIC_ORDERS", "STOPPED_PUSHING",
  ];
  const orderedDecisions = DECISION_ORDER.filter((k) => decisionCounts[k]);

  const PUSH_DECISIONS = ["CONTINUE_UP_VIDEO", "PUSH_NO_UPLOAD"];
  const _pushAll = predictResults.filter((r) => PUSH_DECISIONS.includes(r.final_decision));
  const _maxRecentSold = _pushAll.reduce((m, r) => Math.max(m, r.recent_sold ?? 0), 1);
  const _hasRecentSales = _maxRecentSold > 0;
  // rank = 40% score AI + 60% đơn gần đây (3 ngày, normalize 0–1)
  // nếu chưa có đơn gần đây → xếp theo score thuần
  const topPush = _pushAll
    .map((r) => ({
      ...r,
      _rank: _hasRecentSales
        ? (r.score ?? r.avg_prob_push ?? 0) * 0.4
          + ((r.recent_sold ?? 0) / _maxRecentSold) * 0.6
        : (r.score ?? r.avg_prob_push ?? 0),
    }))
    .sort((a, b) => b._rank - a._rank)
    .slice(0, 5);
  const topPushMediaItems = topPush.map((row) => ({
    entity_type: "product",
    entity_id: row.product_id,
    user_name: row.user_name,
    shop_name: row.shop_name,
  }));
  const {
    getAsset: getTopPushMedia,
    loading: topPushMediaLoading,
  } = useMediaAssets(topPushMediaItems, { maxItems: 5 });

  // Các điểm NỔI BẬT (outlier) — cả cao lẫn thấp, cả shop lẫn cá nhân (seller).
  // Mô tả tiếng Việt, kèm số liệu thật. Mỗi mục Analyze được riêng.
  const notable = useMemo(() => {
    const sum = (acc, k, r) => {
      acc.sold += r.total_items_sold || 0;
      acc.views += r.avg_vv || 0;
      acc.videos += r.total_videos || 0;
      acc.products += 1;
    };
    const byShop = {}, bySeller = {};
    predictResults.forEach((r) => {
      const sk = r.shop_name || "—";
      const uk = r.user_name || "—";
      (byShop[sk] || (byShop[sk] = { shop: sk, sold: 0, views: 0, videos: 0, products: 0 }), sum(byShop[sk], sk, r));
      (bySeller[uk] || (bySeller[uk] = { seller: uk, sold: 0, views: 0, videos: 0, products: 0 }), sum(bySeller[uk], uk, r));
    });
    const shops = Object.values(byShop);
    const sellersArr = Object.values(bySeller).filter((s) => s.seller !== "—");
    const out = [];
    // Fallback client (khi /ai/insights/daily lỗi): mỗi mục 1 câu, số liệu ẩn trong item.
    if (shops.length) {
      const best = [...shops].sort((a, b) => b.sold - a.sold)[0];
      out.push({
        id: "shop-top", tone: "positive", sentence: `Shop ${best.shop} đang dẫn đầu về sản phẩm bán ra từ video trong dữ liệu dự đoán hiện tại.`,
        item: { type: "shop", shop_name: best.shop, sold: best.sold, products: best.products, videos: best.videos, observed_videos: best.videos, video_metric: "observed" },
      });
      const risk = [...shops].filter((s) => s.videos > 0 && s.shop !== best.shop)
        .sort((a, b) => (a.sold - b.sold) || (b.views - a.views))[0];
      if (risk) out.push({
        id: "shop-risk", tone: "warning", sentence: `Shop ${risk.shop} có nhiều video được theo dõi nhưng sản phẩm bán ra từ video còn thấp, nên xem lại.`,
        item: { type: "shop", shop_name: risk.shop, sold: risk.sold, products: risk.products, videos: risk.videos, observed_videos: risk.videos, video_metric: "observed" },
      });
    }
    if (sellersArr.length) {
      const best = [...sellersArr].sort((a, b) => b.sold - a.sold)[0];
      out.push({
        id: "seller-top", tone: "blue", sentence: `${best.seller} đang dẫn đầu về sản phẩm bán ra từ video trong dữ liệu dự đoán hiện tại.`,
        item: { type: "seller", user_name: best.seller, sold: best.sold, videos: best.videos, observed_videos: best.videos, video_metric: "observed" },
      });
      const weak = [...sellersArr].filter((s) => s.videos > 0 && s.seller !== best.seller)
        .sort((a, b) => a.sold - b.sold)[0];
      if (weak) out.push({
        id: "seller-weak", tone: "warning", sentence: `${weak.seller} có video được theo dõi nhưng sản phẩm bán ra từ video còn thấp, cần hỗ trợ.`,
        item: { type: "seller", user_name: weak.seller, sold: weak.sold, videos: weak.videos, observed_videos: weak.videos, video_metric: "observed" },
      });
    }
    return out.slice(0, 5);
  }, [predictResults]);

  // ── Seller/shop performance ────────────────────────────────────────────────
  const performanceRows = useMemo(() =>
    coverageRows.map((row) => {
      let vids = 0, orders = 0;
      last7Dates.forEach((d) =>
        statusRows.forEach((c) => {
          if (row.seller && info[c]?.seller !== row.seller) return;
          if (row.shop && info[c]?.shop !== row.shop) return;
          const cell = dbStatus?.matrix?.ALL?.[c]?.[d];
          if (cell?.imported) { vids += cell.vids || 0; orders += cell.orders || 0; }
        })
      );
      const accs = new Set(
        statusRows
          .filter((c) => (
            (!row.seller || info[c]?.seller === row.seller) &&
            (!row.shop || info[c]?.shop === row.shop)
          ))
          .map((c) => info[c]?.creator_name || c)
      ).size;
      return { ...row, vids, orders, accs };
    }).sort((a, b) => b.orders - a.orders || b.vids - a.vids),
    [coverageRows, last7Dates, statusRows, info, dbStatus]
  );

  const maxPerfVids = Math.max(...performanceRows.map((row) => row.vids), 1);
  const maxPerfOrders = Math.max(...performanceRows.map((row) => row.orders), 1);

  const localAiData = useMemo(() => {
    const pushCount = decisionCounts["CONTINUE_UP_VIDEO"] || 0;
    const watchCount =
      (decisionCounts["ITERATE_MORE_VIDEO"] || 0) +
      (decisionCounts["PENDING"] || 0) +
      (decisionCounts["TEST_BY_MAX_VIEW"] || 0);
    const riskCount =
      (decisionCounts["STOP_UP_VIDEO"] || 0) +
      (decisionCounts["WARNING_UNDER_UPLOADED"] || 0);
    const breakoutCount = decisionCounts["TEST_BY_MAX_VIEW"] || 0;
    return {
      source: aiDaily?.source || "local-ui",
      // Ưu tiên điểm nổi bật do AI chọn (/ai/insights/daily); lỗi thì fallback `notable`.
      insights: aiDaily?.insights?.length ? aiDaily.insights : notable,
      kpis: aiDaily?.kpis || {
        developing: pushCount,
        watching: watchCount,
        risk: riskCount,
        breakout: breakoutCount,
      },
      panel: {
        title: "Tổng quan AI Partner",
        answer: "Dashboard đang dùng dữ liệu ORCAS hiện có trong lúc AI cập nhật. Các nhóm chính vẫn bám theo logic dự đoán hiện tại.",
        reasons: [
          "Nhóm nên đẩy là nhóm có tín hiệu tốt để quay thêm video.",
          "Nhóm cần theo dõi là nhóm còn cần thêm dữ liệu hoặc cần thử thêm nội dung.",
          "Nhóm rủi ro là nhóm nên tạm dừng hoặc kiểm tra lại trước khi quay tiếp.",
        ],
        top_items: topPush.slice(0, 3),
        next_actions: [
          "Ưu tiên nhóm đang có tín hiệu tốt trước.",
          "Sau đó thử tiếp nhóm còn lượt xem hoặc bán ra nhưng chưa đủ chắc.",
          "Tạm dừng hoặc kiểm tra lại nhóm rủi ro.",
        ],
      },
      quick_questions: [
        "Store nào đang mạnh nhất?",
        "Các store được tính như thế nào?",
        "Sản phẩm nào có nhiều đơn từ video nhất ở store nào?",
      ],
    };
  }, [decisionCounts, topPush, notable, aiDaily]);

  // ── Guard: show loading until data arrives ─────────────────────────────────
  const errorMessages = Object.entries(dashboardErrors)
    .filter(([, message]) => Boolean(message))
    .map(([area, message]) => `${area}: ${message}`);

  const openAlerts = ({ kind = "positive", type = "all" } = {}) => {
    const alertKind = kind === "negative" ? "negative" : "positive";
    setAlertView({
      kind: alertKind,
      type: alertKind === "negative" ? type : "all",
    });
    setActiveTab("alerts");
  };

  if (!dbStatus) return <p style={{ padding: 32, color: "var(--text-secondary)" }}>Loading...</p>;

  return (
    <div className="dashboard-page">

      <AiPartnerDashboard
        data={localAiData}
        loading={loadingPredict || (insightPeriod && !aiDaily)}
        onAnalyze={analyzeInsight}
        period={insightPeriod}
        onPeriodChange={setInsightPeriod}
      />

      {errorMessages.length > 0 && (
        <div className="dashboard-error-banner" role="alert">
          <span>{errorMessages.join(" | ")}</span>
          <button type="button" onClick={() => setReloadKey((value) => value + 1)}>Retry</button>
        </div>
      )}

      <DashboardAlertSummaryStrip summary={alertSummary} onOpen={openAlerts} />

      {/* ── Row 1: KPI cards ───────────────────────────────────────────── */}
      <div className="dashboard-kpi-grid">
        <KpiCard label="Sellers" value={sellers.length} accent={UI_COLORS.primary} />
        <KpiCard label="Active Shops" value={activeShops} accent={UI_COLORS.success} />
        <KpiCard label="Active Accounts" value={activeAccounts} accent={UI_COLORS.purple} />
        <KpiCard
          label="Total Orders (from Videos)"
          value={yesterdayTotals.hasData ? yesterdayTotals.orders.toLocaleString() : "—"}
          sub={`Yesterday · ${yesterdayLabel}`}
          accent={UI_COLORS.orders}
        />
        <KpiCard
          label="Total Videos"
          value={yesterdayTotals.hasData ? yesterdayTotals.videos.toLocaleString() : "—"}
          sub={`Yesterday · ${yesterdayLabel}`}
          accent={UI_COLORS.infoAlt}
        />
      </div>

      {/* ── Row 2: Upload coverage + Predict summary ───────────────────── */}
      <div className="dashboard-split-grid">

        {/* Upload Coverage */}
        <div className="card" style={{ margin: 0 }}>
          <div className="card-title">Upload Coverage — Last 7 Days</div>
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse" }}>
              <thead>
                <tr>
                  <th style={{ ...thS, position: "sticky", left: 0, zIndex: 2, background: "var(--bg-card)" }}>
                    {authUser?.role === "admin" ? "Seller" : "Shop"}
                  </th>
                  <th style={{ ...thS, textAlign: "center", width: 44 }}>%</th>
                  {last7Dates.map((d) => (
                    <th key={d} style={{ ...thS, textAlign: "center", minWidth: 38 }}>{fmt(d)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {coverageRows.map((row) => {
                  const pct = coveragePct(row.key);
                  return (
                    <tr key={row.key}>
                      <td style={{ ...tdS, fontWeight: 700, color: "var(--color-primary)", position: "sticky", left: 0, background: "var(--bg-card)", zIndex: 1 }}>{row.label}</td>
                      <td style={{ ...tdS, textAlign: "center" }}>
                        <span style={{ fontSize: 11, fontWeight: 700, color: pct === 100 ? UI_COLORS.success : pct >= 57 ? UI_COLORS.warning : UI_COLORS.urgent }}>
                          {pct}%
                        </span>
                      </td>
                      {last7Dates.map((d) => {
                        const ok = coverageMap[row.key]?.[d];
                        return (
                          <td key={d} style={{ ...tdS, textAlign: "center" }}>
                            <div style={{
                              margin: "0 auto", width: 22, height: 22, borderRadius: 6,
                              background: ok ? UI_RGBA.successSoft : UI_RGBA.warningSoft,
                              border: `1px solid ${ok ? "rgba(34,197,94,0.45)" : "rgba(251,146,60,0.28)"}`,
                              display: "flex", alignItems: "center", justifyContent: "center",
                              fontSize: 11, color: ok ? UI_COLORS.success : UI_COLORS.warning, fontWeight: 700,
                            }}>
                              {ok ? "✓" : "·"}
                            </div>
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        {/* Predict Summary */}
        <div className="card" style={{ margin: 0, display: "flex", flexDirection: "column", gap: 0 }}>
          <div className="card-title">
            Predict Summary
            <span style={{ fontSize: 11, fontWeight: 400, marginLeft: 8, color: "var(--color-text-light)" }}>
              {loadingPredict ? "loading…" : `${predictResults.length} products`}
            </span>
          </div>

          {/* Decision bars — click để lọc trang Predict */}
          <div style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 20 }}>
            {orderedDecisions.map((key) => {
              const count = decisionCounts[key];
              const ui    = getDecisionUI(key);
              const color = DECISION_COLORS[key] || "#94a3b8";
              const pct   = predictResults.length ? (count / predictResults.length) * 100 : 0;
              return (
                <div
                  key={key}
                  onClick={() => { setPredictDecisionFilter(key); setActiveTab("predict"); }}
                  title={`Xem ${count} sản phẩm "${ui.text}" ở trang Predict`}
                  style={{ display: "flex", alignItems: "center", gap: 10, cursor: "pointer",
                           borderRadius: 6, padding: "3px 4px", margin: "-3px -4px",
                           transition: "background 0.15s" }}
                  onMouseEnter={e => e.currentTarget.style.background = "rgba(148,163,184,0.07)"}
                  onMouseLeave={e => e.currentTarget.style.background = "transparent"}
                >
                  <span className={`decision-badge ${ui.className}`} style={{ minWidth: 108, textAlign: "center", fontSize: 11 }}>
                    {ui.text}
                  </span>
                  <div style={{ flex: 1, height: 7, background: "rgba(148,163,184,0.1)", borderRadius: 4, overflow: "hidden" }}>
                    <div style={{ width: `${pct}%`, height: "100%", background: color, borderRadius: 4, opacity: 0.75, transition: "width 0.5s" }} />
                  </div>
                  <span style={{ fontSize: 13, fontWeight: 800, minWidth: 24, textAlign: "right", color }}>{count}</span>
                </div>
              );
            })}
          </div>

          {/* Top push products */}
          {topPush.length > 0 && (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
                <div style={{ fontSize: 11, fontWeight: 700, color: "var(--color-text-light)", letterSpacing: "0.08em", textTransform: "uppercase" }}>
                  Top Push Products
                </div>
                <div style={{ fontSize: 10, color: "var(--color-text-light)", opacity: 0.7 }}>
                  rank = 40% score AI + 60% đơn / 3 ngày
                </div>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {topPush.map((r, i) => {
                  const mediaIdentity = topPushMediaItems[i];
                  const mediaAsset = getTopPushMedia(mediaIdentity);
                  return (
                    <div key={`${r.product_id || r.product}-${i}`} className="dashboard-top-push-row">
                      {/* Số thứ tự */}
                      <div style={{ fontSize: 13, fontWeight: 800, color: i === 0 ? UI_COLORS.primary : "var(--color-text-light)", minWidth: 20, textAlign: "center" }}>
                        #{i + 1}
                      </div>
                      <MediaThumbnail
                        asset={mediaAsset}
                        entityType="product"
                        loading={topPushMediaLoading && !mediaAsset}
                        alt=""
                        className="dashboard-top-push-thumbnail"
                        previewLabel={r.product}
                        sourceLabel="Open product"
                        unavailableLabel="No catalog image"
                      />
                      {/* Tên sản phẩm */}
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div style={{ fontSize: 12, fontWeight: 600, color: "var(--color-text)", whiteSpace: "normal", wordBreak: "break-word", lineHeight: 1.4 }}>{r.product}</div>
                        <div style={{ fontSize: 11, color: "var(--color-text-light)" }}>{r.shop_name} · {r.user_name}</div>
                      </div>
                      {/* Điểm rank + chỉ số */}
                      <div style={{ textAlign: "right", flexShrink: 0 }}>
                        <div style={{ fontSize: 11, fontWeight: 700, color: "#94a3b8" }}>
                          rank {(r._rank * 100).toFixed(0)}
                        </div>
                        <div style={{ fontSize: 11, color: UI_COLORS.success }}>
                          {((r.score ?? r.avg_prob_push ?? 0) * 100).toFixed(1)}% · <span style={{ color: UI_COLORS.orders }}>{r.recent_sold ?? 0} đơn/3d</span>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      </div>

      {/* ── Row 3: Bar chart + Seller table ────────────────────────────── */}
      <div className="dashboard-chart-grid">

        {/* Daily bar chart */}
        <div className="card" style={{ margin: 0 }}>
          <div className="card-title">Videos &amp; Orders — Last 7 Days</div>
          <div style={{ height: 220, minWidth: 0 }}>
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={dailyChartData} margin={{ top: 8, right: 10, left: -14, bottom: 0 }}>
                <CartesianGrid stroke="rgba(148,163,184,0.16)" vertical={false} />
                <XAxis dataKey="name" tick={{ fill: "var(--color-text-light)", fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis yAxisId="left" tick={{ fill: "var(--color-text-light)", fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis yAxisId="right" orientation="right" tick={{ fill: "var(--color-text-light)", fontSize: 11 }} axisLine={false} tickLine={false} />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: "rgba(99,102,241,0.08)" }} />
                <RechartsLegend wrapperStyle={{ color: "var(--color-text-muted)", fontSize: 12 }} />
                <ReBar yAxisId="left" dataKey="videos" name="Videos" fill={UI_COLORS.info} radius={[6, 6, 0, 0]} maxBarSize={34} />
                <ReLine yAxisId="right" type="monotone" dataKey="orders" name="Orders" stroke={UI_COLORS.orders} strokeWidth={3} dot={{ r: 3 }} activeDot={{ r: 5 }} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Seller/shop performance */}
        <div className="card" style={{ margin: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
            <div className="card-title" style={{ margin: 0 }}>
              {authUser?.role === "admin" ? "Seller Performance — 7 Days" : "Shop Performance — 7 Days"}
            </div>
            <div style={{ display: "flex", gap: 12 }}>
              <span style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 11, color: UI_COLORS.primary }}>
                <span style={{ width: 18, height: 5, background: UI_RGBA.primaryBar, borderRadius: 3, display: "inline-block" }} />
                Video
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 11, color: UI_COLORS.orders }}>
                <span style={{ width: 18, height: 5, background: UI_RGBA.ordersBar, borderRadius: 3, display: "inline-block" }} />
                Đơn
              </span>
            </div>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {performanceRows.map(({ key, label, vids, orders, accs }) => (
              <div key={key}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 4 }}>
                  <span style={{ fontSize: 13, fontWeight: 700, color: "var(--color-primary)" }}>{label}</span>
                  <span style={{ fontSize: 11, color: "var(--color-text-light)" }}>{accs} acc</span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 3 }}>
                  <div style={{ flex: 1, height: 6, background: "rgba(148,163,184,0.1)", borderRadius: 3, overflow: "hidden" }}>
                    <div style={{ width: `${(vids / maxPerfVids) * 100}%`, height: "100%", background: UI_RGBA.primaryBar, borderRadius: 3, transition: "width 0.4s" }} />
                  </div>
                  <span style={{ fontSize: 12, fontWeight: 700, color: UI_COLORS.primary, minWidth: 42, textAlign: "right" }}>{vids.toLocaleString()}</span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <div style={{ flex: 1, height: 6, background: "rgba(148,163,184,0.1)", borderRadius: 3, overflow: "hidden" }}>
                    <div style={{ width: `${(orders / maxPerfOrders) * 100}%`, height: "100%", background: UI_RGBA.ordersBar, borderRadius: 3, transition: "width 0.4s" }} />
                  </div>
                  <span style={{ fontSize: 12, fontWeight: 700, color: UI_COLORS.orders, minWidth: 42, textAlign: "right" }}>{orders.toLocaleString()}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

    </div>
  );
}

// ── Sub-components ──────────────────────────────────────────────────────────

const AI_TONES = {
  positive: { bg: "rgba(34,197,94,0.08)", border: "rgba(34,197,94,0.18)", color: "#22c55e", icon: "F" },
  warning:  { bg: "rgba(251,146,60,0.08)", border: "rgba(251,146,60,0.18)", color: "#fb923c", icon: "!" },
  purple:   { bg: "rgba(168,85,247,0.08)", border: "rgba(168,85,247,0.18)", color: "#8b5cf6", icon: "R" },
  blue:     { bg: "rgba(37,99,235,0.08)", border: "rgba(37,99,235,0.18)", color: "#2563eb", icon: "T" },
};

function AiPartnerDashboard({ data, loading, onAnalyze, period = "weekly", onPeriodChange }) {
  const insights = data?.insights || [];
  const dataQuality = data?.data_quality || data?.context?.data_quality_notes || {};
  const sourceLabel = aiSourceLabel(data?.source);
  const freshnessText = dataQuality.latest_report_date
    ? `Dữ liệu mới nhất: ${dataQuality.latest_report_date}${dataQuality.is_data_stale ? " (chưa phải hôm nay)" : ""}`
    : null;
  const title = period === "daily" ? "AI Partner Daily Insight" : "AI Partner Weekly Insight";

  return (
    <div className="card ai-partner-dashboard-card">
      <div className="ai-partner-dashboard-header">
        <div className="ai-partner-dashboard-heading">
          <div className="card-title" style={{ margin: 0 }}>{title}</div>
          <div className="ai-partner-dashboard-source">
            Nguồn: {sourceLabel}{period === "daily" ? " · 1 ngày mới nhất" : " · 7 ngày gần nhất"}
          </div>
          {freshnessText && (
            <div className="ai-partner-dashboard-source" style={{ color: dataQuality.is_data_stale ? "#fb923c" : "var(--color-text-light)" }}>
              {freshnessText}
            </div>
          )}
        </div>
        {/* Toggle Daily | Weekly */}
        <div className="ai-period-toggle">
          {[["daily", "Daily"], ["weekly", "Weekly"]].map(([key, label]) => (
            <button
              key={key}
              onClick={() => onPeriodChange && onPeriodChange(key)}
              className={period === key ? "active" : ""}
              style={{
                background: period === key ? "linear-gradient(135deg,#4f46e5,#06b6d4)" : "transparent",
                color: period === key ? "#fff" : "var(--color-text-light)",
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="ai-insight-list">
        {loading && insights.length === 0 ? (
          [1, 2, 3, 4].map((i) => (
            <div key={i} className="ai-insight-skeleton" />
          ))
        ) : insights.length === 0 ? (
          <div style={{ padding: 14, color: "var(--color-text-light)", fontSize: 13 }}>Chưa có insight.</div>
        ) : (
          insights.map((item) => {
            const tone = AI_TONES[item.tone] || AI_TONES.blue;
            return (
              <div
                className="ai-insight-row"
                key={item.id || item.title}
                style={{
                  background: tone.bg,
                  border: `1px solid ${tone.border}`,
                  "--ai-insight-tone-color": tone.color,
                }}
              >
                <div className="ai-insight-icon" style={{ color: tone.color }}>
                  {tone.icon}
                </div>
                <div style={{ minWidth: 0 }}>
                  <div className="ai-insight-text">
                    {item.sentence || item.title}
                  </div>
                </div>
                <button
                  onClick={() => onAnalyze(item)}
                  className="ai-insight-action"
                >
                  Analyze
                </button>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}

const DASHBOARD_ALERT_TYPE_META = [
  { key: "account_stagnant", kind: "negative", label: "Account \u0111\u1ee9ng view", color: "#94a3b8" },
  { key: "video_crash", kind: "negative", label: "Video t\u1ee5t m\u1ea1nh", color: "#ef4444" },
  { key: "order_collapse", kind: "negative", label: "R\u1edbt \u0111\u01a1n", color: "#f43f5e" },
  { key: "view_breakout", kind: "positive", label: "B\u00f9ng n\u1ed5 view", color: "#22c55e" },
  { key: "high_view_no_sold", kind: "negative", label: "View cao, 0 \u0111\u01a1n", color: "#fb923c" },
  { key: "account_overdue", kind: "negative", label: "Ng\u1eebng upload", color: "#a78bfa" },
];

function DashboardAlertSummaryStrip({ summary, onOpen }) {
  if (!summary) return null;
  const total = summary.total || 0;
  const byType = summary.by_type || {};

  return (
    <div className="card dashboard-alert-card">
      <div className="dashboard-alert-header">
        <div className="dashboard-alert-title-group">
          <div className="dashboard-alert-title">{"C\u1ea3nh b\u00e1o"}</div>
          <div className="dashboard-alert-subtitle">
            {total > 0 ? `${total} ${"c\u1ea3nh b\u00e1o"}` : "Kh\u00f4ng c\u00f3 c\u1ea3nh b\u00e1o"}
          </div>
        </div>
        <button onClick={() => onOpen()} className="dashboard-alert-link">
          {"Xem chi ti\u1ebft"}
        </button>
      </div>

      {total > 0 && (
        <div className="dashboard-alert-grid">
          {DASHBOARD_ALERT_TYPE_META.map((item) => {
            const count = byType[item.key] || 0;
            return (
              <button
                key={item.key}
                onClick={() => onOpen({ kind: item.kind, type: item.key })}
                className="dashboard-alert-chip"
                style={{ "--alert-color": item.color }}
              >
                <span className="dashboard-alert-accent" />
                <span className="dashboard-alert-label">{item.label}</span>
                <span className="dashboard-alert-count">{count}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

const ALERT_TYPE_META = DASHBOARD_ALERT_TYPE_META;

function AlertSummaryStrip({ summary, onOpen }) {
  if (!summary) return null;
  const total = summary.total || 0;
  const byType = summary.by_type || {};
  return (
    <div className="card" style={{ margin: 0, padding: 16 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: total ? 12 : 0, gap: 10, flexWrap: "wrap" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span className="card-title" style={{ margin: 0 }}>🔔 Cảnh báo</span>
          <span style={{ fontSize: 12, color: "var(--color-text-light)" }}>
            {total > 0 ? `${total} cảnh báo` : "Không có cảnh báo"}
          </span>
        </div>
        <button onClick={onOpen} style={{ border: "1px solid rgba(99,102,241,0.25)", background: "rgba(99,102,241,0.07)", color: "#6366f1", fontWeight: 800, padding: "7px 12px", borderRadius: 8, cursor: "pointer", fontSize: 12 }}>
          Xem chi tiết →
        </button>
      </div>
      {total > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 10 }}>
          {ALERT_TYPE_META.map((t) => (
            <button key={t.key} onClick={onOpen}
              style={{ display: "flex", alignItems: "center", gap: 8, padding: "10px 12px", borderRadius: 10,
                border: `1px solid ${t.color}33`, background: `${t.color}14`, cursor: "pointer", textAlign: "left" }}>
              <span style={{ fontSize: 16 }}>{t.icon}</span>
              <span style={{ flex: 1, fontSize: 12, color: "var(--color-text-light)", whiteSpace: "normal", overflowWrap: "anywhere", lineHeight: 1.3 }}>{t.label}</span>
              <span style={{ fontSize: 18, fontWeight: 900, color: t.color }}>{byType[t.key] || 0}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function AiMiniKpi({ label, value, color }) {
  return (
    <div style={{ border: `1px solid ${color}26`, background: `${color}0f`, borderRadius: 8, padding: "12px 14px" }}>
      <div style={{ color, fontSize: 24, fontWeight: 900, lineHeight: 1 }}>{value}</div>
      <div style={{ color: "var(--color-text-muted)", fontSize: 11, fontWeight: 800, textTransform: "uppercase", marginTop: 7 }}>{label}</div>
    </div>
  );
}

function AiPanelMessage({ panel }) {
  const p = panel || {
    answer: "AI Partner đang đọc dữ liệu và sẵn sàng phân tích.",
    reasons: [],
    top_items: [],
  };
  const quality = p.data_quality || {};
  const meta = [
    p.source ? aiSourceLabel(p.source) : null,
    quality.latest_report_date ? `Dữ liệu mới nhất: ${quality.latest_report_date}${quality.is_data_stale ? " (chưa phải hôm nay)" : ""}` : null,
  ].filter(Boolean).join(" | ");

  return (
    <div style={{ border: "1px solid var(--color-border-light)", borderRadius: 12, padding: 14, background: "rgba(255,255,255,0.03)", alignSelf: "flex-start", width: "100%" }}>
      {p.title && (
        <div style={{ fontSize: 14, lineHeight: 1.35, fontWeight: 900, color: "var(--color-text)", marginBottom: 8, overflowWrap: "anywhere" }}>
          {p.title}
        </div>
      )}
      {meta && (
        <div style={{ fontSize: 11, color: quality.is_data_stale ? "#fb923c" : "var(--color-text-light)", marginBottom: 8 }}>
          {meta}
        </div>
      )}
      <div style={{ fontSize: 13, lineHeight: 1.55, color: "var(--color-text)", marginBottom: 12, whiteSpace: "pre-wrap" }}>
        {p.answer || "AI Partner đang đọc dữ liệu và sẵn sàng phân tích."}
      </div>

      {p.chart && <AiChatChart chart={p.chart} />}

      {p.reasons?.length > 0 && (
        <>
          <div style={{ fontSize: 12, fontWeight: 900, color: "var(--color-text)", marginBottom: 8 }}>Vì sao?</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 7, marginBottom: 14 }}>
            {p.reasons.slice(0, 4).map((reason, i) => (
              <div key={i} style={{ display: "flex", gap: 8, fontSize: 12, color: "var(--color-text-muted)", lineHeight: 1.4 }}>
                <span style={{ color: "#22c55e", fontWeight: 900 }}>OK</span>
                <span>{reason}</span>
              </div>
            ))}
          </div>
        </>
      )}

      {p.top_items?.length > 0 && (
        <>
          <div style={{ fontSize: 12, fontWeight: 900, color: "var(--color-text)", marginBottom: 8 }}>Mục nổi bật:</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 5, marginBottom: p.next_actions?.length ? 14 : 0 }}>
            {p.top_items.slice(0, 5).map((item, i) => (
              <div key={i} style={{ display: "flex", justifyContent: "space-between", gap: 8, fontSize: 12 }}>
                <span style={{ color: "var(--color-text)", minWidth: 0, overflowWrap: "anywhere", whiteSpace: "normal", lineHeight: 1.35 }}>{i + 1}. {panelItemName(item)}</span>
                <span style={{ color: "#22c55e", fontWeight: 800, flexShrink: 0 }}>{panelItemValue(item)}</span>
              </div>
            ))}
          </div>
        </>
      )}

      {p.next_actions?.length > 0 && (
        <>
          <div style={{ fontSize: 12, fontWeight: 900, color: "var(--color-text)", marginBottom: 8 }}>Gợi ý tiếp theo:</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {p.next_actions.slice(0, 4).map((action, i) => (
              <div key={i} style={{ fontSize: 12, color: "var(--color-text-muted)", lineHeight: 1.4 }}>
                {i + 1}. {action}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function AiChatChart({ chart }) {
  const data = Array.isArray(chart?.data) ? chart.data : [];
  const series = Array.isArray(chart?.series) ? chart.series : [];
  const xKey = chart?.xKey || "name";
  if (!data.length || !series.length) return null;
  const isLine = chart.type === "line";

  return (
    <div style={{
      border: "1px solid var(--color-border-light)",
      borderRadius: 10,
      background: "rgba(15,23,42,0.18)",
      padding: "12px 10px 8px",
      marginBottom: 14,
    }}>
      <div style={{ padding: "0 4px 8px" }}>
        <div style={{ fontSize: 12, fontWeight: 900, color: "var(--color-text)" }}>{chart.title || "Biểu đồ"}</div>
        {chart.subtitle && (
          <div style={{ fontSize: 11, color: "var(--color-text-light)", marginTop: 2 }}>{chart.subtitle}</div>
        )}
      </div>
      <div style={{ width: "100%", height: 230, minWidth: 0 }}>
        <ResponsiveContainer width="100%" height="100%">
          {isLine ? (
            <ComposedChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
              <CartesianGrid stroke="rgba(148,163,184,0.16)" vertical={false} />
              <XAxis dataKey={xKey} tick={{ fill: "var(--color-text-light)", fontSize: 10 }} axisLine={false} tickLine={false} />
              <YAxis tick={{ fill: "var(--color-text-light)", fontSize: 10 }} axisLine={false} tickLine={false} />
              <Tooltip content={<ChartTooltip />} cursor={{ stroke: "rgba(99,102,241,0.35)" }} />
              <RechartsLegend wrapperStyle={{ color: "var(--color-text-muted)", fontSize: 11 }} />
              {series.map((s) => (
                <ReLine
                  key={s.key}
                  type="monotone"
                  dataKey={s.key}
                  name={s.label || s.key}
                  stroke={s.color || "#60a5fa"}
                  strokeWidth={3}
                  dot={{ r: 3 }}
                  activeDot={{ r: 5 }}
                />
              ))}
            </ComposedChart>
          ) : (
            <ReBarChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
              <CartesianGrid stroke="rgba(148,163,184,0.16)" vertical={false} />
              <XAxis dataKey={xKey} tick={{ fill: "var(--color-text-light)", fontSize: 10 }} axisLine={false} tickLine={false} interval={0} />
              <YAxis tick={{ fill: "var(--color-text-light)", fontSize: 10 }} axisLine={false} tickLine={false} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: "rgba(99,102,241,0.08)" }} />
              <RechartsLegend wrapperStyle={{ color: "var(--color-text-muted)", fontSize: 11 }} />
              {series.map((s, index) => (
                <ReBar
                  key={s.key}
                  dataKey={s.key}
                  name={s.label || s.key}
                  fill={s.color || (index ? "#60a5fa" : "#22c55e")}
                  radius={[5, 5, 0, 0]}
                  maxBarSize={26}
                />
              ))}
            </ReBarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function ChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div style={{
      border: "1px solid rgba(148,163,184,0.24)",
      background: "rgba(15,23,42,0.88)",
      backdropFilter: "blur(12px)",
      borderRadius: 10,
      padding: "8px 10px",
      boxShadow: "0 12px 28px rgba(0,0,0,0.24)",
    }}>
      <div style={{ fontSize: 11, fontWeight: 900, color: "#f8fafc", marginBottom: 5 }}>{label}</div>
      {payload.map((item) => (
        <div key={item.dataKey} style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 11, color: "#cbd5e1", lineHeight: 1.5 }}>
          <span style={{ width: 8, height: 8, borderRadius: 3, background: item.color, flexShrink: 0 }} />
          <span>{item.name}</span>
          <span style={{ marginLeft: "auto", fontWeight: 900, color: "#fff" }}>{Number(item.value || 0).toLocaleString()}</span>
        </div>
      ))}
    </div>
  );
}

function panelItemName(item) {
  if (!item || typeof item !== "object") return String(item || "N/A");
  return item.name || item.product || item.creator_name || item.shop_name || item.user_name || "N/A";
}

function panelItemValue(item) {
  if (!item || typeof item !== "object") return "";
  if (item.value) return item.value;
  if (item.avg_vv !== undefined) return `${Number(item.avg_vv || 0).toLocaleString()} lượt xem trung bình`;
  if (item.total_items_sold !== undefined) return `${item.total_items_sold} sản phẩm bán ra`;
  if (item.orders !== undefined) return `${item.orders} đơn từ video`;
  if (item.videos !== undefined) return `${item.videos} video`;
  return "";
}

function aiSourceLabel(source) {
  if (source === "nvidia-deepseek" || source === "gemini") return "AI Partner";
  if (source === "orcas-analytics") return "dữ liệu ORCAS";
  if (source === "local-ui") return "dữ liệu trên màn hình";
  if (source === "local") return "AI Partner";
  return "dữ liệu ORCAS";
}

function KpiCard({ label, value, sub, accent, loading }) {
  return (
    <div className="card kpi-card" style={{ margin: 0, padding: "16px 18px", textAlign: "center" }}>
      <div style={{ fontSize: 30, fontWeight: 900, color: accent, lineHeight: 1 }}>
        {loading ? "…" : value}
      </div>
      <div style={{ fontSize: 11, fontWeight: 700, color: "var(--color-text-muted)", marginTop: 6, textTransform: "uppercase", letterSpacing: "0.07em" }}>
        {label}
      </div>
      {sub && <div style={{ fontSize: 11, color: "var(--color-text-light)", marginTop: 3 }}>{sub}</div>}
    </div>
  );
}

function Bar({ value, max, color, hasData }) {
  const h = hasData ? Math.max((value / max) * 100, value > 0 ? 6 : 3) : 3;
  return (
    <div style={{
      flex: 1, height: `${h}px`, background: hasData ? color : "rgba(148,163,184,0.12)",
      borderRadius: "3px 3px 0 0", transition: "height 0.4s", alignSelf: "flex-end",
    }} />
  );
}

function Legend({ color, label }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--color-text-muted)" }}>
      <div style={{ width: 12, height: 12, background: color, borderRadius: 2 }} />
      {label}
    </div>
  );
}

// Shared table cell styles
const thS = {
  padding: "8px 10px",
  fontSize: 11,
  fontWeight: 700,
  color: "var(--color-text-muted)",
  textTransform: "uppercase",
  letterSpacing: "0.06em",
  borderBottom: "1px solid var(--color-border)",
  background: "rgba(148,163,184,0.04)",
  whiteSpace: "nowrap",
};
const tdS = {
  padding: "7px 10px",
  fontSize: 13,
  borderBottom: "1px solid var(--color-border-light)",
  color: "var(--color-text)",
};
