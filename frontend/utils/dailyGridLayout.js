export const DAILY_GRID_WIDTHS = Object.freeze({
  seller: 100,
  shop: 112,
  account: 170,
  day: 49,
  mobileSeller: 64,
  mobileShop: 76,
  mobileAccount: 90,
  mobileDay: 40,
});

export const DAILY_DETAIL_STICKY_WIDTH =
  DAILY_GRID_WIDTHS.seller + DAILY_GRID_WIDTHS.shop + DAILY_GRID_WIDTHS.account;

export const DAILY_DETAIL_MOBILE_STICKY_WIDTH =
  DAILY_GRID_WIDTHS.mobileSeller + DAILY_GRID_WIDTHS.mobileShop + DAILY_GRID_WIDTHS.mobileAccount;

function dailyGridWidth(stickyWidth, dayCount, dayWidth) {
  return stickyWidth + dayCount * dayWidth;
}

export function dailyGridClassName() {
  return "data-grid daily-grid";
}

export function dailyGridStyle(stickyWidth, dayCount, mobileStickyWidth) {
  return {
    "--daily-grid-width": `${dailyGridWidth(stickyWidth, dayCount, DAILY_GRID_WIDTHS.day)}px`,
    "--daily-grid-mobile-width": `${dailyGridWidth(
      mobileStickyWidth,
      dayCount,
      DAILY_GRID_WIDTHS.mobileDay
    )}px`,
  };
}

export function dailySummaryStickyWidth(columns) {
  return columns.reduce(
    (total, col) => total + (col.key === "shop" ? DAILY_GRID_WIDTHS.shop : DAILY_GRID_WIDTHS.seller),
    0
  );
}

export function dailySummaryMobileStickyWidth(columns) {
  return columns.reduce(
    (total, col) =>
      total + (col.key === "shop" ? DAILY_GRID_WIDTHS.mobileShop : DAILY_GRID_WIDTHS.mobileSeller),
    0
  );
}
