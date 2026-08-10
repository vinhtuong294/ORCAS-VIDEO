import { API_BASE, apiHeaders } from "../utils/constants";

const GET_CACHE_TTL_MS = 60_000;
const DEFAULT_REQUEST_TIMEOUT_MS = 45_000;
const getCache = new Map();

function authHeaders(headers = {}) {
  const token = localStorage.getItem("auth_token");
  const baseHeaders = apiHeaders(headers);
  return token ? { ...baseHeaders, Authorization: `Bearer ${token}` } : baseHeaders;
}

export function clearApiCache() {
  getCache.clear();
}

function handleUnauthorized() {
  localStorage.removeItem("auth_token");
  localStorage.removeItem("auth_user");
  if (window.location.pathname !== "/") {
    window.location.href = "/";
  } else {
    window.location.reload();
  }
}

async function requestJson(path, options = {}) {
  const { cacheTtlMs, timeoutMs = DEFAULT_REQUEST_TIMEOUT_MS, signal, ...fetchOptions } = options;
  const controller = new AbortController();
  let timedOut = false;
  const forwardAbort = () => controller.abort(signal?.reason);
  if (signal?.aborted) {
    forwardAbort();
  } else if (signal) {
    signal.addEventListener("abort", forwardAbort, { once: true });
  }
  const timeoutId = timeoutMs > 0
    ? window.setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs)
    : null;

  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...fetchOptions,
      signal: controller.signal,
      headers: authHeaders(fetchOptions.headers || {}),
    });
    if (res.status === 401) {
      handleUnauthorized();
    }
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "Server error" }));
      const requestError = new Error(err.message || err.detail || `HTTP ${res.status}`);
      requestError.status = res.status;
      requestError.code = err.message || err.detail || "";
      requestError.payload = err;
      throw requestError;
    }
    return res.json();
  } catch (error) {
    if (error?.name === "AbortError") {
      if (!timedOut) throw error;
      throw new Error("Request timed out. Vui lòng thử lại.");
    }
    if (error instanceof TypeError && error.message === "Failed to fetch") {
      throw new Error("Cannot connect to backend. Check Docker/backend and refresh.");
    }
    throw error;
  } finally {
    if (timeoutId) window.clearTimeout(timeoutId);
    if (signal) signal.removeEventListener("abort", forwardAbort);
  }
}

export async function apiFetch(path, options = {}) {
  const { preserveCache = false, ...requestOptions } = options;
  const method = (requestOptions.method || "GET").toUpperCase();
  const defaultTtl = method === "GET" && !requestOptions.signal ? GET_CACHE_TTL_MS : 0;
  const ttl = requestOptions.cacheTtlMs ?? defaultTtl;

  if (method === "GET" && ttl > 0) {
    const token = localStorage.getItem("auth_token") || "";
    const key = `${token}:${path}`;
    const now = Date.now();
    const cached = getCache.get(key);
    if (cached && cached.expiresAt > now) return cached.promise;

    const promise = requestJson(path, requestOptions).catch((error) => {
      getCache.delete(key);
      throw error;
    });
    getCache.set(key, { expiresAt: now + ttl, promise });
    return promise;
  }

  const result = await requestJson(path, requestOptions);
  if (!preserveCache) clearApiCache();
  return result;
}

function getDownloadFilename(disposition, fallback) {
  if (!disposition) return fallback;
  const utfMatch = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utfMatch?.[1]) return decodeURIComponent(utfMatch[1].replace(/"/g, ""));
  const match = disposition.match(/filename="?([^";]+)"?/i);
  return match?.[1] || fallback;
}

export async function apiDownload(path, fallbackFilename = "download.xlsx") {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: authHeaders(),
  });
  if (res.status === 401) {
    handleUnauthorized();
  }
  if (!res.ok) {
    const contentType = res.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const err = await res.json().catch(() => ({ detail: "Server error" }));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    throw new Error(`HTTP ${res.status}`);
  }
  return {
    blob: await res.blob(),
    filename: getDownloadFilename(res.headers.get("content-disposition"), fallbackFilename),
  };
}

export async function apiBlob(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    cache: "no-store",
    headers: authHeaders(options.headers || {}),
  });
  if (res.status === 401) {
    handleUnauthorized();
  }
  if (!res.ok) {
    const contentType = res.headers.get("content-type") || "";
    const payload = contentType.includes("application/json")
      ? await res.json().catch(() => ({}))
      : {};
    const error = new Error(payload.message || payload.detail || `HTTP ${res.status}`);
    error.status = res.status;
    error.code = payload.message || payload.detail || "";
    error.payload = payload;
    throw error;
  }
  return {
    blob: await res.blob(),
    headers: res.headers,
  };
}

export async function apiDelete(path, body = null) {
  const options = { method: "DELETE" };
  if (body) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const result = await apiFetch(path, options);
  clearApiCache();
  return result;
}

export async function apiPost(path, body) {
  const result = await apiFetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  clearApiCache();
  return result;
}

export async function apiPostForm(path, formData) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (res.status === 401) {
    handleUnauthorized();
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Server error" }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  const result = await res.json();
  clearApiCache();
  return result;
}
