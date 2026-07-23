import { useEffect } from "react";
import { apiFetch } from "./useApi";
import { announceCaptchaRequired } from "../utils/captchaEvents";

export const VIDEO_PREFETCH_LIMIT = 3;
export const VIDEO_PREFETCH_DEBOUNCE_MS = 650;

const acceptedVideoIds = new Set();
const pendingVideoIds = new Set();
let blockedForSession = false;

function cleanValue(value) {
  return typeof value === "string" ? value.trim() : "";
}

function playbackToken(playbackUrl) {
  const value = cleanValue(playbackUrl);
  if (!value.startsWith("/media/video/play?")) return "";
  try {
    const parsed = new URL(value, window.location.origin);
    if (parsed.pathname !== "/media/video/play") return "";
    return cleanValue(parsed.searchParams.get("token"));
  } catch {
    return "";
  }
}

function prefetchCandidates(assets) {
  const candidates = [];
  const seen = new Set();
  for (const asset of Array.isArray(assets) ? assets : []) {
    const entityId = cleanValue(asset?.entity_id);
    const token = playbackToken(asset?.playback_url);
    if (!entityId || !token || seen.has(entityId)) continue;
    seen.add(entityId);
    candidates.push({ entityId, token });
    if (candidates.length >= VIDEO_PREFETCH_LIMIT) break;
  }
  return candidates;
}

export function useVideoPrefetch(assets = [], options = {}) {
  const enabled = options.enabled !== false;
  const signature = JSON.stringify(prefetchCandidates(assets));

  useEffect(() => {
    if (!enabled || blockedForSession) return undefined;
    const candidates = JSON.parse(signature).filter((candidate) => (
      !acceptedVideoIds.has(candidate.entityId)
      && !pendingVideoIds.has(candidate.entityId)
    ));
    if (candidates.length === 0) return undefined;

    const controller = new AbortController();
    candidates.forEach((candidate) => pendingVideoIds.add(candidate.entityId));
    const timer = window.setTimeout(() => {
      apiFetch("/media/video/prefetch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tokens: candidates.map((candidate) => candidate.token) }),
        cacheTtlMs: 0,
        timeoutMs: 10_000,
        preserveCache: true,
        signal: controller.signal,
      })
        .then((payload) => {
          const acceptedIds = new Set(
            (Array.isArray(payload?.items) ? payload.items : [])
              .filter((item) => ["queued", "cached", "deduplicated"].includes(item?.status))
              .map((item) => cleanValue(item?.videoId))
          );
          candidates.forEach((candidate) => {
            pendingVideoIds.delete(candidate.entityId);
            if (acceptedIds.has(candidate.entityId)) acceptedVideoIds.add(candidate.entityId);
          });
        })
        .catch((error) => {
          candidates.forEach((candidate) => pendingVideoIds.delete(candidate.entityId));
          if (error?.name === "AbortError") return;
          const code = cleanValue(error?.code).toUpperCase();
          if (error?.status === 403 || error?.status === 429) blockedForSession = true;
          if (code === "CAPTCHA_DETECTED") {
            announceCaptchaRequired(error?.payload || null);
          }
        });
    }, VIDEO_PREFETCH_DEBOUNCE_MS);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
      candidates.forEach((candidate) => pendingVideoIds.delete(candidate.entityId));
    };
  }, [enabled, signature]);
}

export default useVideoPrefetch;
