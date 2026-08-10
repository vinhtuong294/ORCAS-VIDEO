import React, { useEffect, useState } from "react";
import { AppProvider, useAppContext } from "./context/AppContext";
import { AiPartnerProvider } from "./context/AiPartnerContext";
import AiPartnerWidget from "./components/AiPartnerWidget";
import CaptchaChallengeModal from "./components/CaptchaChallengeModal";
import { useInitialData } from "./hooks/useInitialData";
import { apiFetch } from "./hooks/useApi";
import { getPeriodDateRange } from "./utils/datePeriods";
import { canAccessTab } from "./utils/constants";
import Header from "./components/Header";
import FilterBar from "./components/FilterBar";
import LoginPage from "./components/LoginPage";
import DashboardTab from "./components/tabs/DashboardTab";
import TrendingViewTab from "./components/tabs/TrendingViewTab";
import AlertsTab from "./components/tabs/AlertsTab";
import PredictTab from "./components/tabs/PredictTab";
import OriginalTab from "./components/tabs/OriginalTab";
import DatabaseTab from "./components/tabs/DatabaseTab";
import ReportTab from "./components/tabs/ReportTab";
import VideosTab from "./components/tabs/VideosTab";
import OrdersTab from "./components/tabs/OrdersTab";
import ShopsTab from "./components/tabs/ShopsTab";

function getStoredUser() {
  try {
    const token = localStorage.getItem("auth_token");
    const user = localStorage.getItem("auth_user");
    if (token && user) return JSON.parse(user);
  } catch {}
  return null;
}

export default function App() {
  const [authUser, setAuthUser] = useState(getStoredUser);
  const initialData = useInitialData(Boolean(authUser));

  const handleLogin = (user) => {
    setAuthUser(user);
  };

  const handleLogout = () => {
    localStorage.removeItem("auth_token");
    localStorage.removeItem("auth_user");
    setAuthUser(null);
  };

  useEffect(() => {
    if (!authUser?.username) return;
    let cancelled = false;
    apiFetch("/auth/me", { cacheTtlMs: 0 })
      .then((data) => {
        if (cancelled) return;
        const refreshedUser = {
          username: data.username,
          full_name: data.full_name,
          email: data.email,
          role: data.role,
          seller_name: data.seller_name || "",
          approval_status: data.approval_status || "approved",
        };
        localStorage.setItem("auth_user", JSON.stringify(refreshedUser));
        setAuthUser(refreshedUser);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [authUser?.username]);

  useEffect(() => {
    const dates = initialData.dbStatus?.dates || [];
    if (!authUser || dates.length === 0) return;

    const timeoutId = window.setTimeout(() => {
      const last7Dates = getPeriodDateRange(dates, "7");
      const params = new URLSearchParams();
      if (last7Dates.startDate) params.set("start_date", last7Dates.startDate);
      if (last7Dates.endDate) params.set("end_date", last7Dates.endDate);
      const reportQuery = params.toString() ? `?${params.toString()}` : "";

      if (["admin", "lead"].includes(authUser?.role)) {
        apiFetch(`/reports/summary${reportQuery}`, { cacheTtlMs: 300_000 }).catch(() => {});
      }
      if (authUser?.role !== "lead") {
        apiFetch("/alerts", { cacheTtlMs: 300_000 }).catch(() => {});
      }
    }, 1500);

    return () => window.clearTimeout(timeoutId);
  }, [authUser, initialData.dbStatus]);

  if (!authUser) {
    return <LoginPage onLogin={handleLogin} />;
  }

  return (
    <AppProvider {...initialData} authUser={authUser}>
      <AiPartnerProvider initialOpen={true}>
        {/* App background */}
        <div className="bg-base">
          <div className="bg-grid" />
        </div>

        <div className="app-layout">
          <Header authUser={authUser} onLogout={handleLogout} onAuthUserChange={setAuthUser} />
          <main className="main-content">
            <AppContent authUser={authUser} />
          </main>
        </div>

        {/* AI Partner nổi — hiện ở mọi trang, giữ lịch sử chat */}
        <AiPartnerWidget />
        <CaptchaChallengeModal authUser={authUser} />
      </AiPartnerProvider>
    </AppProvider>
  );
}

function AppContent({ authUser }) {
  const { activeTab, setActiveTab } = useAppContext();

  const [originalStartDate, setOriginalStartDate] = useState("");
  const [originalEndDate, setOriginalEndDate] = useState("");

  useEffect(() => {
    if (!canAccessTab(activeTab, authUser)) {
      setActiveTab("dashboard");
    }
  }, [activeTab, authUser, setActiveTab]);

  if (!canAccessTab(activeTab, authUser)) {
    return <DashboardTab />;
  }

  return (
    <>
      {!["predict", "database", "dashboard", "trending", "alerts", "report", "shops"].includes(activeTab) && (
        <FilterBar>
          {activeTab === "original" && (
            <>
              <div style={{ flex: 1, minWidth: "150px" }}>
                <label className="label">From Date</label>
                <input
                  type="date"
                  value={originalStartDate}
                  onChange={(e) => setOriginalStartDate(e.target.value)}
                  className="input"
                />
              </div>
              <div style={{ flex: 1, minWidth: "150px" }}>
                <label className="label">To Date</label>
                <input
                  type="date"
                  value={originalEndDate}
                  onChange={(e) => setOriginalEndDate(e.target.value)}
                  className="input"
                />
              </div>
            </>
          )}
        </FilterBar>
      )}

      {activeTab === "dashboard" && <DashboardTab />}
      {activeTab === "trending" && <TrendingViewTab />}
      {activeTab === "alerts" && <AlertsTab />}
      {activeTab === "predict" && <PredictTab />}
      {activeTab === "original" && (
        <OriginalTab
          startDate={originalStartDate}
          endDate={originalEndDate}
          onStartDateChange={setOriginalStartDate}
          onEndDateChange={setOriginalEndDate}
        />
      )}
      {activeTab === "database" && <DatabaseTab />}
      {activeTab === "report" && <ReportTab />}
      {activeTab === "videos" && <VideosTab />}
      {activeTab === "orders" && <OrdersTab />}
      {activeTab === "shops" && <ShopsTab />}
    </>
  );
}
