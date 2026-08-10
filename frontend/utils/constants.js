const localApiBase =
  typeof window !== "undefined" && ["localhost", "127.0.0.1"].includes(window.location.hostname)
    ? `${window.location.protocol}//127.0.0.1:8000`
    : "";

export const API_BASE = import.meta.env.VITE_API_BASE || localApiBase;
// Set VITE_API_BASE for deployed frontend builds when the API is hosted separately.

export const USE_NGROK_WARNING_SKIP =
  typeof API_BASE === "string" &&
  (API_BASE.includes(".ngrok-free.") || API_BASE.includes(".ngrok.app") || API_BASE.includes(".ngrok.io"));

export function apiHeaders(headers = {}) {
  return USE_NGROK_WARNING_SKIP ? { "ngrok-skip-browser-warning": "1", ...headers } : headers;
}

export const USERS = [
  "AnhLTN", "NhanNV", "NhiHTP", "HauNM", "LyDNH", "TrangNTH",
  "ThuyCNT", "DuyenNTM", "NghiaBH", "TuongPV", "NhiVTM", "MoPT", "VyHTT"
];

export const TABS = [
  { key: "dashboard", label: "DASHBOARD" },
  { key: "trending", label: "TRENDING VIEW" },
  { key: "alerts", label: "ALERTS" },
  { key: "predict", label: "PREDICT" },
  // { key: "original", label: "ORIGINAL" },  // tạm ẩn — chưa dùng
  { key: "database", label: "DATABASE" },
  { key: "report", label: "REPORT" },
  { key: "videos", label: "VIDEOS" },
  { key: "orders", label: "ORDERS" },
  { key: "shops", label: "MANAGE" },
];

export const DEFAULT_TAB = "dashboard";
export const TAB_KEYS = TABS.map((tab) => tab.key);

export function isKnownTab(tabKey) {
  return TAB_KEYS.includes(tabKey);
}

export function canAccessTab(tabKey, authUser) {
  if (authUser?.role === "lead") {
    return ["dashboard", "trending", "alerts", "predict", "report", "videos", "orders", "shops"].includes(tabKey);
  }
  return true;
}

export function getVisibleTabs(authUser) {
  return TABS.filter((tab) => canAccessTab(tab.key, authUser));
}
