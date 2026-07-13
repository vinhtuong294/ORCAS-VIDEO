import React from "react";
import { useAppContext } from "../context/AppContext";
import SearchableSelect from "./shared/SearchableSelect";
import MultiSelectDropdown from "./shared/MultiSelectDropdown";
import PeriodFilter from "./shared/PeriodFilter";

export default function FilterBar({ children }) {
  const {
    activeTab,
    dashboardUserFilter, setDashboardUserFilter,
    predictShopFilter, setPredictShopFilter,
    dailyShopFilter, setDailyShopFilter,
    dailyChannelFilter, setDailyChannelFilter,
    dailyShopStatusFilter, setDailyShopStatusFilter,
    dailyChannelStatusFilter, setDailyChannelStatusFilter,
    selectedPeriod, setSelectedPeriod,
    periodCustomRange, setPeriodCustomRange,
    viewMode, setViewMode,
    sortedShops, availableMonths, authUser,
    filteredDates, dbStatus,
  } = useAppContext();

  const usesDailyPeriod = ["videos", "orders"].includes(activeTab);
  const sellerOptions = [...new Set(sortedShops.map((shop) => shop.user_name).filter(Boolean))].sort();
  const shopStatusByName = React.useMemo(
    () => new Map(sortedShops.map((shop) => [shop.shop_name, shop.status || "active"])),
    [sortedShops]
  );
  const dailyShopOptions = React.useMemo(() => {
    const shops = new Map();

    sortedShops.forEach((shop) => {
      if (dashboardUserFilter.length > 0 && !dashboardUserFilter.includes(shop.user_name)) return;
      const status = shop.status || "active";
      if (dailyShopStatusFilter !== "ALL" && status !== dailyShopStatusFilter) return;
      shops.set(shop.shop_name, {
        value: shop.shop_name,
        label: shop.shop_name,
        sub: `${shop.user_name}${status !== "active" ? ` - ${status}` : ""}`,
      });
    });

    (dbStatus?.status_rows || []).forEach((rowKey) => {
      const info = dbStatus?.creators_info?.[rowKey];
      if (!info?.shop) return;
      if (dashboardUserFilter.length > 0 && !dashboardUserFilter.includes(info.seller || "N/A")) return;
      const status = info.shop_status || shopStatusByName.get(info.shop) || "active";
      if (dailyShopStatusFilter !== "ALL" && status !== dailyShopStatusFilter) return;
      if (!shops.has(info.shop)) {
        shops.set(info.shop, {
          value: info.shop,
          label: info.shop,
          sub: `${info.seller || "N/A"}${status !== "active" ? ` - ${status}` : ""}`,
        });
      }
    });

    return [{ value: "", label: "All shops" }, ...Array.from(shops.values()).sort((a, b) => a.label.localeCompare(b.label))];
  }, [dashboardUserFilter, dailyShopStatusFilter, dbStatus, shopStatusByName, sortedShops]);

  const dailyChannelOptions = React.useMemo(() => {
    const rows = (dbStatus?.status_rows || [])
      .map((rowKey) => {
        const info = dbStatus?.creators_info?.[rowKey];
        if (!info) return null;
        const shop = info.shop || "N/A";
        const shopStatus = info.shop_status || shopStatusByName.get(shop) || "active";
        const creatorStatus = info.creator_status || "active";
        if (dashboardUserFilter.length > 0 && !dashboardUserFilter.includes(info.seller || "N/A")) return null;
        if (dailyShopFilter && dailyShopFilter !== "ALL" && shop !== dailyShopFilter) return null;
        if (dailyShopStatusFilter !== "ALL" && shopStatus !== dailyShopStatusFilter) return null;
        if (dailyChannelStatusFilter !== "ALL" && creatorStatus !== dailyChannelStatusFilter) return null;
        return {
          value: rowKey,
          label: info.creator_name || rowKey,
          sub: `${shop} - ${info.seller || "N/A"}${creatorStatus !== "active" ? ` - ${creatorStatus}` : ""}`,
        };
      })
      .filter(Boolean)
      .sort((a, b) => a.label.localeCompare(b.label) || a.sub.localeCompare(b.sub));

    return [{ value: "", label: "All channels" }, ...rows];
  }, [
    dashboardUserFilter,
    dailyChannelStatusFilter,
    dailyShopFilter,
    dailyShopStatusFilter,
    dbStatus,
    shopStatusByName,
  ]);

  return (
    <div className={`filter-container ${usesDailyPeriod ? "daily-filter-container" : ""}`}>
      {children}

      {activeTab === "original" && (
        <div style={{ flex: 1, minWidth: "150px" }}>
          <label className="label">Filter by Shop</label>
          <SearchableSelect
            value={predictShopFilter}
            onChange={setPredictShopFilter}
            placeholder="Search shop..."
            options={[
              { value: "", label: "-- Select Shop --" },
              { value: "ALL", label: "All Shops" },
              ...sortedShops.map((shop) => ({ value: shop.shop_name, label: shop.shop_name, sub: shop.user_name })),
            ]}
          />
        </div>
      )}

      {usesDailyPeriod && (
        <PeriodFilter
          label="Period (US, GMT-7)"
          value={selectedPeriod}
          onChange={setSelectedPeriod}
          dates={dbStatus?.dates || []}
          availableMonths={availableMonths}
          customStartDate={periodCustomRange.startDate}
          customEndDate={periodCustomRange.endDate}
          onCustomStartDateChange={(startDate) => setPeriodCustomRange((prev) => ({ ...prev, startDate }))}
          onCustomEndDateChange={(endDate) => setPeriodCustomRange((prev) => ({ ...prev, endDate }))}
          includeCurrentUSWeek
          style={{ flex: "0 0 300px" }}
        />
      )}

      {authUser?.role === "admin" && !["predict", "shops", "database", "dashboard"].includes(activeTab) && (
        <MultiSelectDropdown
          label={usesDailyPeriod ? "Seller" : "Filter Sellers"}
          options={sellerOptions}
          value={dashboardUserFilter}
          onChange={setDashboardUserFilter}
          placeholder="All sellers"
          minWidth={usesDailyPeriod ? 210 : 220}
          style={{ flex: usesDailyPeriod ? "0 0 210px" : "0 0 220px" }}
        />
      )}

      {usesDailyPeriod && (
        <div className="daily-filter-field daily-shop-filter">
          <label className="label">Shop</label>
          <SearchableSelect
            value={dailyShopFilter}
            onChange={(value) => {
              setDailyShopFilter(value);
              setDailyChannelFilter("");
            }}
            placeholder="All shops"
            options={dailyShopOptions}
          />
        </div>
      )}

      {usesDailyPeriod && (
        <div className="daily-filter-field daily-channel-filter">
          <label className="label">Channel</label>
          <SearchableSelect
            value={dailyChannelFilter}
            onChange={setDailyChannelFilter}
            placeholder="All channels"
            options={dailyChannelOptions}
          />
        </div>
      )}

      {usesDailyPeriod && (
        <div className="daily-status-filter">
          <div className="daily-status-controls">
            <div className="daily-status-field">
              <label className="label">Shop status</label>
              <span className="select-caret-wrap daily-status-select-wrap">
                <select
                  className="select daily-status-select has-custom-caret"
                  value={dailyShopStatusFilter}
                  onChange={(event) => {
                    setDailyShopStatusFilter(event.target.value);
                    setDailyShopFilter("");
                    setDailyChannelFilter("");
                  }}
                >
                  <option value="ALL">All status</option>
                  <option value="active">Active</option>
                  <option value="pending">Pending</option>
                  <option value="die">Die</option>
                </select>
                <span className="select-caret" aria-hidden="true" />
              </span>
            </div>
            <div className="daily-status-field">
              <label className="label">Channel status</label>
              <span className="select-caret-wrap daily-status-select-wrap">
                <select
                  className="select daily-status-select has-custom-caret"
                  value={dailyChannelStatusFilter}
                  onChange={(event) => {
                    setDailyChannelStatusFilter(event.target.value);
                    setDailyChannelFilter("");
                  }}
                >
                  <option value="ALL">All status</option>
                  <option value="active">Active</option>
                  <option value="pending">Pending</option>
                  <option value="die">Die</option>
                </select>
                <span className="select-caret" aria-hidden="true" />
              </span>
            </div>
          </div>
        </div>
      )}

      {usesDailyPeriod && (
        <div className="daily-view-mode">
          <label className="label">View Mode</label>
          <div className="flex gap-10">
            <button
              onClick={() => setViewMode("detail")}
              className={`btn-toggle ${viewMode === "detail" ? "active" : "inactive"}`}
            >
              Detail
            </button>
            <button
              onClick={() => setViewMode("total")}
              className={`btn-toggle ${viewMode === "total" ? "active" : "inactive"}`}
            >
              Total
            </button>
          </div>
        </div>
      )}

      {usesDailyPeriod && filteredDates.length === 0 && (
        <div className="period-range-empty">No dates in selected period</div>
      )}
    </div>
  );
}
