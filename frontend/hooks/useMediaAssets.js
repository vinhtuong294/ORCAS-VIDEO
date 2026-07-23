import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "./useApi";
import {
  announceCaptchaRequired,
  MEDIA_RETRY_EVENT,
} from "../utils/captchaEvents";

export const MEDIA_ASSET_TTL_MS = 10 * 60 * 1000;
export const MEDIA_ASSET_NEGATIVE_TTL_MS = 2 * 60 * 1000;
export const MAX_MEDIA_ITEMS_PER_REQUEST = 100;
// Resolve one row per HTTP request so a slow TikTok page cannot hold back the
// other thumbnails in the same JSON response. A small worker pool keeps the
// browser and backend bounded while allowing completed rows to paint at once.
export const MEDIA_RESOLVE_BATCH_SIZE = 1;
export const MEDIA_RESOLVE_MAX_CONCURRENT_BATCHES = 3;
export const MEDIA_RESOLVE_TIMEOUT_MS = 90 * 1000;
export const MEDIA_RESOLVE_MAX_RETRIES = 2;
export const MEDIA_RESOLVE_RETRY_BASE_DELAY_MS = 1000;

const assetCache = new Map();
const inFlightRequests = new Map();

function isCompatibleMediaAsset(asset) {
  if (!asset) return true;
  const entityType = cleanIdentityValue(asset.entity_type).toLowerCase();
  const source = cleanIdentityValue(asset.source).toLowerCase();

  // Product artwork must come from the product catalog/crawler. Older API
  // versions cached representative video covers as product images; never
  // render those stale records, even if an older backend returns one.
  return !(entityType === "product" && source === "tiktok_oembed");
}

function cleanIdentityValue(value) {
  if (value === null || value === undefined) return "";
  return String(value).trim();
}

export function normalizeMediaIdentity(item) {
  if (!item || typeof item !== "object") return null;

  const entityType = cleanIdentityValue(item.entity_type).toLowerCase();
  const entityId = cleanIdentityValue(item.entity_id);
  if (!entityType || !entityId) return null;

  return {
    entity_type: entityType,
    entity_id: entityId,
    user_name: cleanIdentityValue(item.user_name),
    shop_name: cleanIdentityValue(item.shop_name),
  };
}

export function mediaAssetKey(item) {
  const identity = normalizeMediaIdentity(item);
  if (!identity) return "";

  return JSON.stringify([
    identity.entity_type,
    identity.entity_id,
    identity.user_name,
    identity.shop_name,
  ]);
}

export const getMediaAssetKey = mediaAssetKey;

function uniqueMediaIdentities(items, limit) {
  if (!Array.isArray(items) || limit <= 0) return [];

  const identities = [];
  const seen = new Set();

  for (const item of items) {
    const identity = normalizeMediaIdentity(item);
    if (!identity) continue;

    const key = mediaAssetKey(identity);
    if (seen.has(key)) continue;

    seen.add(key);
    identities.push(identity);
    if (identities.length >= limit) break;
  }

  return identities.sort((left, right) => (
    mediaAssetKey(left).localeCompare(mediaAssetKey(right))
  ));
}

function getFreshCacheEntry(key, now = Date.now()) {
  const entry = assetCache.get(key);
  if (!entry) return null;

  if (entry.expiresAt <= now || !isCompatibleMediaAsset(entry.asset)) {
    assetCache.delete(key);
    return null;
  }

  return entry;
}

function ttlForAsset(asset) {
  const status = cleanIdentityValue(asset?.status).toLowerCase();
  const isNegative = status === "missing" || status === "failed" || status === "error";
  const hasImage = Boolean(asset?.thumbnail_url || asset?.image_url);
  return !isNegative && hasImage ? MEDIA_ASSET_TTL_MS : MEDIA_ASSET_NEGATIVE_TTL_MS;
}

function cacheResolvedAssets(payload, requestedIdentities) {
  const responseAssets = Array.isArray(payload?.assets)
    ? payload.assets
    : Array.isArray(payload?.items)
      ? payload.items
      : [];
  const resolvedByKey = new Map();

  responseAssets.forEach((asset) => {
    const identity = normalizeMediaIdentity(asset);
    if (!identity || !isCompatibleMediaAsset(asset)) return;

    const canonicalKey = mediaAssetKey(identity);
    resolvedByKey.set(canonicalKey, {
      ...asset,
      ...identity,
      key: cleanIdentityValue(asset.key) || canonicalKey,
    });
  });

  const cachedAt = Date.now();
  requestedIdentities.forEach((identity) => {
    const key = mediaAssetKey(identity);
    const asset = resolvedByKey.get(key) || null;
    assetCache.set(key, {
      asset,
      expiresAt: cachedAt + ttlForAsset(asset),
    });
  });

  return requestedIdentities.map((identity) => {
    const key = mediaAssetKey(identity);
    return assetCache.get(key)?.asset || null;
  });
}

function createAbortError() {
  const error = new Error("Media asset request was aborted");
  error.name = "AbortError";
  return error;
}

function waitForMediaRetry(delayMs, signal) {
  if (signal?.aborted) return Promise.reject(createAbortError());

  return new Promise((resolve, reject) => {
    let retryTimer = null;
    let settled = false;

    const cleanup = () => {
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      if (signal) signal.removeEventListener("abort", handleAbort);
    };
    const finish = (callback, value) => {
      if (settled) return;
      settled = true;
      cleanup();
      callback(value);
    };
    const handleAbort = () => finish(reject, createAbortError());

    retryTimer = window.setTimeout(() => finish(resolve), delayMs);
    if (signal) signal.addEventListener("abort", handleAbort, { once: true });
    if (signal?.aborted) handleAbort();
  });
}

function releaseRequestConsumer(request, consumer) {
  request.consumers.delete(consumer);
  if (request.settled || request.consumers.size > 0) return;

  if (inFlightRequests.get(request.signature) === request) {
    inFlightRequests.delete(request.signature);
  }
  request.controller.abort();
}

function subscribeToRequest(request, signal) {
  const consumer = Symbol("media-request-consumer");
  request.consumers.add(consumer);

  return new Promise((resolve, reject) => {
    let finished = false;

    const finish = (callback, value) => {
      if (finished) return;
      finished = true;
      if (signal) signal.removeEventListener("abort", handleAbort);
      releaseRequestConsumer(request, consumer);
      callback(value);
    };

    const handleAbort = () => finish(reject, createAbortError());

    if (signal?.aborted) {
      handleAbort();
      return;
    }

    if (signal) signal.addEventListener("abort", handleAbort, { once: true });
    request.promise.then(
      (assets) => finish(resolve, assets),
      (error) => finish(reject, error)
    );
  });
}

function resolveMediaBatch(identities, signal) {
  if (signal?.aborted) return Promise.reject(createAbortError());

  const signature = JSON.stringify(identities.map(mediaAssetKey));
  let request = inFlightRequests.get(signature);

  if (!request) {
    const controller = new AbortController();
    request = {
      signature,
      controller,
      consumers: new Set(),
      settled: false,
      promise: null,
    };

    request.promise = apiFetch("/media/resolve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: identities }),
      cacheTtlMs: 0,
      timeoutMs: MEDIA_RESOLVE_TIMEOUT_MS,
      signal: controller.signal,
    })
      .then((payload) => cacheResolvedAssets(payload, identities))
      .finally(() => {
        request.settled = true;
        if (inFlightRequests.get(signature) === request) {
          inFlightRequests.delete(signature);
        }
      });

    inFlightRequests.set(signature, request);
  }

  return subscribeToRequest(request, signal);
}

async function resolveMediaAssets(identities, signal, onBatchResolved) {
  const batches = [];
  for (let start = 0; start < identities.length; start += MEDIA_RESOLVE_BATCH_SIZE) {
    batches.push(identities.slice(start, start + MEDIA_RESOLVE_BATCH_SIZE));
  }

  const assetsByBatch = new Array(batches.length);
  let nextBatchIndex = 0;

  const resolveNextBatch = async () => {
    while (nextBatchIndex < batches.length) {
      if (signal?.aborted) throw createAbortError();

      const batchIndex = nextBatchIndex;
      nextBatchIndex += 1;
      const batch = batches[batchIndex];
      let retriesUsed = 0;

      while (true) {
        try {
          const batchAssets = await resolveMediaBatch(batch, signal);
          assetsByBatch[batchIndex] = batchAssets;
          if (!signal?.aborted) onBatchResolved?.(batchAssets);
          break;
      } catch (requestError) {
        if (requestError?.name === "AbortError" || signal?.aborted) {
          throw createAbortError();
        }
        if (
          requestError?.status === 403
          || cleanIdentityValue(requestError?.code).toUpperCase() === "CAPTCHA_DETECTED"
        ) {
          announceCaptchaRequired(requestError?.payload || null);
          throw requestError;
        }
        if (retriesUsed >= MEDIA_RESOLVE_MAX_RETRIES) throw requestError;

          const retryDelay = MEDIA_RESOLVE_RETRY_BASE_DELAY_MS * (2 ** retriesUsed);
          retriesUsed += 1;
          await waitForMediaRetry(retryDelay, signal);
        }
      }
    }
  };

  const workerCount = Math.min(
    MEDIA_RESOLVE_MAX_CONCURRENT_BATCHES,
    batches.length
  );
  await Promise.all(Array.from({ length: workerCount }, resolveNextBatch));
  return assetsByBatch.flat();
}

function nextCacheExpiry(identities) {
  let nextExpiry = Infinity;
  identities.forEach((identity) => {
    const entry = getFreshCacheEntry(mediaAssetKey(identity));
    if (entry) nextExpiry = Math.min(nextExpiry, entry.expiresAt);
  });
  return nextExpiry;
}

export function clearMediaAssetCache(items) {
  if (!Array.isArray(items)) {
    assetCache.clear();
    return;
  }

  items.forEach((item) => {
    const key = mediaAssetKey(item);
    if (key) assetCache.delete(key);
  });
}

/**
 * Resolve media only for the rows supplied by the caller. Pass table.pageRows,
 * not the complete dataset, so pagination naturally bounds network work.
 */
export function useMediaAssets(items = [], options = {}) {
  const enabled = options.enabled !== false;
  const requestedLimit = Number(options.maxItems);
  const maxItems = Number.isFinite(requestedLimit) && requestedLimit > 0
    ? Math.min(Math.floor(requestedLimit), MAX_MEDIA_ITEMS_PER_REQUEST)
    : MAX_MEDIA_ITEMS_PER_REQUEST;

  const serializedIdentities = JSON.stringify(uniqueMediaIdentities(items, maxItems));
  const identities = useMemo(
    () => JSON.parse(serializedIdentities),
    [serializedIdentities]
  );

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [cacheRevision, setCacheRevision] = useState(0);
  const [renderRevision, setRenderRevision] = useState(0);

  useEffect(() => {
    const handleMediaRetry = () => {
      clearMediaAssetCache(identities);
      setError(null);
      setCacheRevision((revision) => revision + 1);
    };
    window.addEventListener(MEDIA_RETRY_EVENT, handleMediaRetry);
    return () => window.removeEventListener(MEDIA_RETRY_EVENT, handleMediaRetry);
  }, [identities]);

  useEffect(() => {
    let expiryTimer = null;
    const controller = new AbortController();

    const scheduleExpiryRefresh = () => {
      const expiresAt = nextCacheExpiry(identities);
      if (!Number.isFinite(expiresAt)) return;

      const delay = Math.max(0, expiresAt - Date.now() + 25);
      expiryTimer = window.setTimeout(() => {
        setCacheRevision((revision) => revision + 1);
      }, delay);
    };

    if (!enabled || identities.length === 0) {
      setLoading(false);
      setError(null);
      return () => controller.abort();
    }

    const missingIdentities = identities.filter((identity) => (
      !getFreshCacheEntry(mediaAssetKey(identity))
    ));

    if (missingIdentities.length === 0) {
      setLoading(false);
      setError(null);
      scheduleExpiryRefresh();
      return () => {
        controller.abort();
        if (expiryTimer) window.clearTimeout(expiryTimer);
      };
    }

    setLoading(true);
    setError(null);

    resolveMediaAssets(missingIdentities, controller.signal, () => {
      // Batch results are already in the shared cache. Re-render immediately so
      // a cold page fills progressively while later batches stay sequential.
      setRenderRevision((revision) => revision + 1);
    })
      .then(() => {
        if (controller.signal.aborted) return;
        setLoading(false);
        setCacheRevision((revision) => revision + 1);
        scheduleExpiryRefresh();
      })
      .catch((requestError) => {
        if (requestError?.name === "AbortError" || controller.signal.aborted) return;
        setLoading(false);
        setError(requestError);
      });

    return () => {
      controller.abort();
      if (expiryTimer) window.clearTimeout(expiryTimer);
    };
  }, [cacheRevision, enabled, identities]);

  const getAsset = useCallback((item) => {
    const key = mediaAssetKey(item);
    if (!key) return null;
    return getFreshCacheEntry(key)?.asset || null;
  }, [cacheRevision, renderRevision]);

  const refresh = useCallback(() => {
    clearMediaAssetCache(identities);
    setCacheRevision((revision) => revision + 1);
  }, [identities]);

  return {
    getAsset,
    loading,
    error,
    refresh,
  };
}

export default useMediaAssets;
