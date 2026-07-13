import React, { createContext, useContext, useState, useMemo, useEffect, useCallback } from "react";
import { CURRENT_US_WEEK_PERIOD, filterDatesByPeriod } from "../utils/datePeriods";
import { DEFAULT_TAB, isKnownTab } from "../utils/constants";

const AppContext = createContext(null);
const ACTIVE_TAB_STORAGE_KEY = "orcas_active_tab";
const ACTIVE_TAB_QUERY_KEY = "tab";

function readTabFromHash() {
  if (typeof window === "undefined") return "";
  return window.location.hash.replace(/^#\/?/, "");
}

function getInitialActiveTab() {
  if (typeof window === "undefined") return DEFAULT_TAB;

  try {
    const params = new URLSearchParams(window.location.search);
    const urlTab = params.get(ACTIVE_TAB_QUERY_KEY);
    if (isKnownTab(urlTab)) return urlTab;

    const hashTab = readTabFromHash();
    if (isKnownTab(hashTab)) return hashTab;

    const storedTab = localStorage.getItem(ACTIVE_TAB_STORAGE_KEY);
    if (isKnownTab(storedTab)) return storedTab;
  } catch {}

  return DEFAULT_TAB;
}

function syncActiveTabUrl(tabKey) {
  if (typeof window === "undefined" || !isKnownTab(tabKey)) return;

  try {
    localStorage.setItem(ACTIVE_TAB_STORAGE_KEY, tabKey);

    const url = new URL(window.location.href);
    if (tabKey === DEFAULT_TAB) {
      url.searchParams.delete(ACTIVE_TAB_QUERY_KEY);
    } else {
      url.searchParams.set(ACTIVE_TAB_QUERY_KEY, tabKey);
    }

    const hashTab = readTabFromHash();
    if (isKnownTab(hashTab)) url.hash = "";

    const nextUrl = `${url.pathname}${url.search}${url.hash}`;
    const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (nextUrl !== currentUrl) {
      window.history.replaceState({}, "", nextUrl);
    }
  } catch {}
}

export function AppProvider({ children, shops, creators, dbStatus, loadInitialData, authUser }) {
  const [activeTab, setActiveTabState] = useState(getInitialActiveTab);
  const setActiveTab = useCallback((tabKey) => {
    setActiveTabState(isKnownTab(tabKey) ? tabKey : DEFAULT_TAB);
  }, []);
  const [alertView, setAlertView] = useState({ kind: "positive", type: "all" });
  const [pendingAiQuestion, setPendingAiQuestion] = useState("");
  const [dashboardUserFilter, setDashboardUserFilter] = useState([]);
  const [predictShopFilter, setPredictShopFilter] = useState("");
  const [dailyShopFilter, setDailyShopFilter] = useState("");
  const [dailyChannelFilter, setDailyChannelFilter] = useState("");
  const [dailyShopStatusFilter, setDailyShopStatusFilter] = useState("active");
  const [dailyChannelStatusFilter, setDailyChannelStatusFilter] = useState("active");
  const [selectedPeriod, setSelectedPeriod] = useState(CURRENT_US_WEEK_PERIOD);
  const [periodCustomRange, setPeriodCustomRange] = useState({ startDate: "", endDate: "" });
  const [predictDecisionFilter, setPredictDecisionFilter] = useState("");
  const [dbDateFilter, setDbDateFilter] = useState(CURRENT_US_WEEK_PERIOD);
  const [dbCustomRange, setDbCustomRange] = useState({ startDate: "", endDate: "" });
  const [viewMode, setViewMode] = useState("detail");

  useEffect(() => {
    syncActiveTabUrl(activeTab);
  }, [activeTab]);

  const sortedShops = useMemo(
    () => [...shops].sort((a, b) => a.shop_name.localeCompare(b.shop_name)),
    [shops]
  );

  const availableMonths = useMemo(() => {
    if (!dbStatus?.dates) return [];
    const months = dbStatus.dates.map((d) => d.substring(0, 7));
    return [...new Set(months)].sort().reverse();
  }, [dbStatus]);

  const filteredDates = useMemo(() => {
    if (!dbStatus?.dates) return [];
    return filterDatesByPeriod(
      dbStatus.dates,
      selectedPeriod,
      periodCustomRange.startDate,
      periodCustomRange.endDate
    );
  }, [dbStatus, selectedPeriod, periodCustomRange]);

  const groupedFilteredDates = useMemo(() => {
    const map = {};
    filteredDates.forEach((d) => {
      const month = d.substring(0, 7);
      if (!map[month]) map[month] = [];
      map[month].push(d);
    });
    return map;
  }, [filteredDates]);

  const dbFilteredDates = useMemo(() => {
    if (!dbStatus?.dates) return [];
    return filterDatesByPeriod(
      dbStatus.dates,
      dbDateFilter,
      dbCustomRange.startDate,
      dbCustomRange.endDate
    );
  }, [dbStatus, dbDateFilter, dbCustomRange]);

  const dbGroupedFilteredDates = useMemo(() => {
    const map = {};
    dbFilteredDates.forEach((d) => {
      const month = d.substring(0, 7);
      if (!map[month]) map[month] = [];
      map[month].push(d);
    });
    return map;
  }, [dbFilteredDates]);

  const activeCreators = useMemo(() => {
    const statusRows = dbStatus?.status_rows || dbStatus?.creators || [];
    if (!statusRows.length) return [];
    const shopStatusByName = new Map(shops.map((shop) => [shop.shop_name, shop.status || "active"]));

    return statusRows
      .filter((c) => {
        const info = dbStatus.creators_info?.[c];
        const seller = info?.seller || "N/A";
        const shop = info?.shop || "N/A";
        const shopStatus = info?.shop_status || shopStatusByName.get(shop) || "active";
        const creatorStatus = info?.creator_status || "active";

        if (dashboardUserFilter.length > 0 && !dashboardUserFilter.includes(seller)) return false;
        if (dailyShopFilter && dailyShopFilter !== "ALL" && shop !== dailyShopFilter) return false;
        if (dailyChannelFilter && c !== dailyChannelFilter) return false;
        if (dailyShopStatusFilter !== "ALL" && shopStatus !== dailyShopStatusFilter) return false;
        if (dailyChannelStatusFilter !== "ALL" && creatorStatus !== dailyChannelStatusFilter) return false;
        return true;
      })
      .sort((a, b) => {
        const sellerA = dbStatus.creators_info?.[a]?.seller || "";
        const sellerB = dbStatus.creators_info?.[b]?.seller || "";
        const shopA = dbStatus.creators_info?.[a]?.shop || "";
        const shopB = dbStatus.creators_info?.[b]?.shop || "";
        const creatorA = dbStatus.creators_info?.[a]?.creator_name || a;
        const creatorB = dbStatus.creators_info?.[b]?.creator_name || b;
        return sellerA.localeCompare(sellerB) || shopA.localeCompare(shopB) || creatorA.localeCompare(creatorB);
      });
  }, [dbStatus, dashboardUserFilter, dailyChannelFilter, dailyChannelStatusFilter, dailyShopFilter, dailyShopStatusFilter, shops]);

  const value = {
    activeTab, setActiveTab,
    alertView, setAlertView,
    pendingAiQuestion, setPendingAiQuestion,
    dashboardUserFilter, setDashboardUserFilter,
    predictShopFilter, setPredictShopFilter,
    dailyShopFilter, setDailyShopFilter,
    dailyChannelFilter, setDailyChannelFilter,
    dailyShopStatusFilter, setDailyShopStatusFilter,
    dailyChannelStatusFilter, setDailyChannelStatusFilter,
    selectedMonth: selectedPeriod, setSelectedMonth: setSelectedPeriod,
    selectedPeriod, setSelectedPeriod, periodCustomRange, setPeriodCustomRange,
    predictDecisionFilter, setPredictDecisionFilter,
    viewMode, setViewMode,
    authUser, shops, sortedShops, creators, dbStatus, loadInitialData,
    availableMonths, filteredDates, groupedFilteredDates, activeCreators,
    dbDateFilter, setDbDateFilter, dbCustomRange, setDbCustomRange, dbFilteredDates, dbGroupedFilteredDates,
  };

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useAppContext() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("useAppContext must be used within AppProvider");
  return ctx;
}
