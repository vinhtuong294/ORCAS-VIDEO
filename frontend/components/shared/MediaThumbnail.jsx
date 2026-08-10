import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ExternalLink, ImageOff, Play, X } from "lucide-react";
import { API_BASE, USE_NGROK_WARNING_SKIP, apiHeaders } from "../../utils/constants";

const TIKTOK_VIDEO_ID_PATTERN = /^\d{10,30}$/;
const TIKTOK_VIDEO_PATH_PATTERN = /\/video\/(\d{10,30})(?:[/?#]|$)/i;
const TIKTOK_PLAYER_ORIGIN = "https://www.tiktok.com";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "video[controls]",
  "[tabindex]:not([tabindex='-1'])",
].join(",");

function joinClassNames(...classNames) {
  return classNames.filter(Boolean).join(" ");
}

function cleanUrl(value) {
  return typeof value === "string" ? value.trim() : "";
}

function safeExternalUrl(value) {
  const url = cleanUrl(value);
  return /^https?:\/\//i.test(url) ? url : "";
}

function resolveSignedPlaybackUrl(value) {
  const url = cleanUrl(value);
  if (!url.startsWith("/media/video/play?token=")) return "";
  return `${API_BASE}${url}`;
}

function requiresHeaderVideoFetch(videoUrl) {
  return Boolean(
    USE_NGROK_WARNING_SKIP
    && API_BASE
    && cleanUrl(videoUrl).startsWith(API_BASE)
  );
}

function resolveTikTokVideoId(asset, sourceUrl) {
  const entityId = cleanUrl(asset?.entity_id);
  if (TIKTOK_VIDEO_ID_PATTERN.test(entityId)) return entityId;

  const canonicalUrl = safeExternalUrl(sourceUrl);
  return canonicalUrl.match(TIKTOK_VIDEO_PATH_PATTERN)?.[1] || "";
}

function buildTikTokPlayerUrl(videoId) {
  if (!TIKTOK_VIDEO_ID_PATTERN.test(videoId)) return "";
  const options = new URLSearchParams({
    autoplay: "0",
    loop: "0",
    controls: "1",
    progress_bar: "1",
    play_button: "1",
    volume_control: "1",
    fullscreen_button: "1",
    timestamp: "1",
    music_info: "1",
    description: "1",
    rel: "0",
    native_context_menu: "0",
    closed_caption: "1",
  });
  return `${TIKTOK_PLAYER_ORIGIN}/player/v1/${videoId}?${options.toString()}`;
}

function MediaSourceLink({ href, label, className = "" }) {
  if (!href) return null;

  return (
    <a
      className={joinClassNames("media-thumbnail__source-link", className)}
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      referrerPolicy="no-referrer"
      aria-label={`${label} (opens in a new tab)`}
    >
      <ExternalLink size={14} strokeWidth={2} aria-hidden="true" />
      <span className="media-thumbnail__source-label">{label}</span>
    </a>
  );
}

function MediaPreviewDialog({
  imageUrl,
  alt,
  dialogLabel,
  entityType,
  videoEmbedUrl,
  videoUrl,
  sourceUrl,
  sourceLabel,
  onClose,
  onImageError,
  onVideoError,
}) {
  const dialogRef = useRef(null);
  const closeButtonRef = useRef(null);
  const embedRef = useRef(null);
  const [embedLoaded, setEmbedLoaded] = useState(false);
  const [directVideoLoaded, setDirectVideoLoaded] = useState(false);
  const [playableVideoUrl, setPlayableVideoUrl] = useState("");

  useEffect(() => {
    setEmbedLoaded(false);
    if (!videoEmbedUrl) return undefined;

    const handlePlayerMessage = (event) => {
      if (
        event.origin !== TIKTOK_PLAYER_ORIGIN
        || event.source !== embedRef.current?.contentWindow
        || !event.data?.["x-tiktok-player"]
      ) return;
      if (event.data.type === "onPlayerReady") setEmbedLoaded(true);
      if (event.data.type === "onPlayerError") onVideoError();
    };

    window.addEventListener("message", handlePlayerMessage);
    return () => window.removeEventListener("message", handlePlayerMessage);
  }, [onVideoError, videoEmbedUrl]);

  useEffect(() => {
    setDirectVideoLoaded(false);
    setPlayableVideoUrl("");
    if (!videoUrl) return undefined;

    if (!requiresHeaderVideoFetch(videoUrl)) {
      setPlayableVideoUrl(videoUrl);
      return undefined;
    }

    const controller = new AbortController();
    let objectUrl = "";

    fetch(videoUrl, {
      headers: apiHeaders({
        Accept: "video/mp4,video/*;q=0.9,*/*;q=0.1",
      }),
      signal: controller.signal,
    })
      .then(async (response) => {
        const contentType = String(response.headers.get("content-type") || "").toLowerCase();
        if (!response.ok || !contentType.startsWith("video/")) {
          throw new Error(`VIDEO_PLAYBACK_HTTP_${response.status}`);
        }
        return response.blob();
      })
      .then((blob) => {
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(blob);
        setPlayableVideoUrl(objectUrl);
      })
      .catch((error) => {
        if (error?.name !== "AbortError") onVideoError();
      });

    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [onVideoError, videoUrl]);

  useEffect(() => {
    const previouslyFocused = document.activeElement;
    const focusFrame = window.requestAnimationFrame(() => {
      closeButtonRef.current?.focus({ preventScroll: true });
    });

    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }

      if (event.key !== "Tab") return;
      const dialog = dialogRef.current;
      if (!dialog) return;

      const focusable = Array.from(dialog.querySelectorAll(FOCUSABLE_SELECTOR));
      if (focusable.length === 0) {
        event.preventDefault();
        dialog.focus();
        return;
      }

      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      window.cancelAnimationFrame(focusFrame);
      document.removeEventListener("keydown", handleKeyDown);
      if (previouslyFocused?.focus) {
        previouslyFocused.focus({ preventScroll: true });
      }
    };
  }, [onClose]);

  if (typeof document === "undefined") return null;

  return createPortal(
    <div
      className="media-preview__backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        ref={dialogRef}
        className={joinClassNames("media-preview", `media-preview--${entityType}`)}
        role="dialog"
        aria-modal="true"
        aria-label={dialogLabel}
        tabIndex={-1}
      >
        <div className="media-preview__toolbar">
          <MediaSourceLink
            href={sourceUrl}
            label={sourceLabel}
            className="media-preview__source-link"
          />
          <button
            ref={closeButtonRef}
            type="button"
            className="media-preview__close"
            onClick={onClose}
            aria-label="Close media preview"
          >
            <X size={20} strokeWidth={2} aria-hidden="true" />
          </button>
        </div>

        <div
          className={joinClassNames(
            "media-preview__canvas",
            entityType === "video" ? "media-preview__canvas--video" : ""
          )}
        >
          {entityType === "video" && videoEmbedUrl ? (
            <div className="media-preview__embed-shell">
              <iframe
                ref={embedRef}
                className="media-preview__video-embed"
                src={videoEmbedUrl}
                title={alt || dialogLabel}
                allow="autoplay; encrypted-media; fullscreen; picture-in-picture"
                allowFullScreen
                loading="eager"
                referrerPolicy="strict-origin-when-cross-origin"
                onLoad={() => setEmbedLoaded(true)}
                onError={onVideoError}
              />
              {!embedLoaded ? (
                <div className="media-preview__embed-loading" role="status">
                  Đang tải video TikTok...
                </div>
              ) : null}
            </div>
          ) : entityType === "video" && videoUrl ? (
            <video
              className="media-preview__video"
              src={playableVideoUrl || undefined}
              poster={imageUrl}
              controls
              playsInline
              preload="metadata"
              referrerPolicy="no-referrer"
              aria-label={alt || dialogLabel}
              onLoadedMetadata={() => setDirectVideoLoaded(true)}
              onCanPlay={() => setDirectVideoLoaded(true)}
              onError={onVideoError}
            />
          ) : (
            <>
              <img
                className="media-preview__image"
                src={imageUrl}
                alt={alt}
                loading="lazy"
                decoding="async"
                referrerPolicy="no-referrer"
                onError={onImageError}
              />
              {entityType === "video" ? (
                <span className="media-preview__fallback-note" role="status">
                  Video unavailable — showing cover
                </span>
              ) : null}
            </>
          )}
          {entityType === "video" && videoUrl && !directVideoLoaded ? (
            <div className="media-preview__video-loading" role="status">
              Đang chuẩn bị video...
            </div>
          ) : null}
        </div>
      </section>
    </div>,
    document.body
  );
}

/**
 * Compact product/video artwork with an accessible full-size preview.
 * Aspect ratios are provided as CSS hooks: product (1:1) and video (9:16).
 */
export default function MediaThumbnail({
  asset = null,
  entityType,
  src,
  previewSrc,
  canonicalUrl,
  alt = "",
  loading = false,
  className = "",
  imageClassName = "",
  previewLabel,
  sourceLabel,
  unavailableLabel = "Image unavailable",
}) {
  const [imageFailed, setImageFailed] = useState(false);
  const [videoFailed, setVideoFailed] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);

  const type = String(entityType || asset?.entity_type || "product").toLowerCase() === "video"
    ? "video"
    : "product";
  const thumbnailUrl = cleanUrl(src) || cleanUrl(asset?.thumbnail_url) || cleanUrl(asset?.image_url);
  const fullImageUrl = cleanUrl(previewSrc) || cleanUrl(asset?.image_url) || thumbnailUrl;
  const sourceUrl = safeExternalUrl(canonicalUrl || asset?.canonical_url);
  const videoId = type === "video" ? resolveTikTokVideoId(asset, sourceUrl) : "";
  const signedPlaybackUrl = type === "video"
    ? resolveSignedPlaybackUrl(asset?.playback_url)
    : "";
  const videoEmbedUrl = signedPlaybackUrl ? "" : buildTikTokPlayerUrl(videoId);
  const videoUrl = type === "video"
    ? signedPlaybackUrl || (!videoEmbedUrl ? safeExternalUrl(asset?.video_url) : "")
    : "";
  const resolvedSourceLabel = sourceLabel || asset?.source || "Source";
  const resolvedUnavailableLabel = String(asset?.source || "").toLowerCase() === "captcha_detected"
    ? "Lỗi Captcha"
    : unavailableLabel;
  const dialogLabel = previewLabel || asset?.display_name || `${type} image preview`;
  const hasImage = Boolean(thumbnailUrl) && !imageFailed;
  const hasPlayableVideo = Boolean(videoEmbedUrl || videoUrl) && !videoFailed;

  const closePreview = useCallback(() => setPreviewOpen(false), []);
  const handleImageError = useCallback(() => {
    setImageFailed(true);
    setPreviewOpen(false);
  }, []);
  const handleVideoError = useCallback(() => {
    setVideoFailed(true);
  }, []);

  useEffect(() => {
    setImageFailed(false);
    setVideoFailed(false);
    setPreviewOpen(false);
  }, [fullImageUrl, thumbnailUrl, videoEmbedUrl, videoUrl]);

  const rootClassName = joinClassNames(
    "media-thumbnail",
    `media-thumbnail--${type}`,
    loading ? "media-thumbnail--loading" : "",
    !hasImage && !loading ? "media-thumbnail--empty" : "",
    className
  );
  const frameClassName = joinClassNames(
    "media-thumbnail__frame",
    type === "video"
      ? "media-thumbnail__frame--portrait"
      : "media-thumbnail__frame--square"
  );

  return (
    <div className={rootClassName}>
      {loading ? (
        <div className={joinClassNames(frameClassName, "media-thumbnail__skeleton")} role="status">
          <span className="media-thumbnail__skeleton-shimmer" aria-hidden="true" />
          <span className="media-thumbnail__status-text">Loading image</span>
        </div>
      ) : hasImage ? (
        <button
          type="button"
          className={joinClassNames(frameClassName, "media-thumbnail__preview-trigger")}
          onClick={() => setPreviewOpen(true)}
          aria-label={`Open ${dialogLabel}`}
        >
          <img
            className={joinClassNames("media-thumbnail__image", imageClassName)}
            src={thumbnailUrl}
            alt={alt}
            loading="lazy"
            decoding="async"
            referrerPolicy="no-referrer"
            onError={handleImageError}
          />
          {type === "video" && hasPlayableVideo ? (
            <span className="media-thumbnail__play" aria-hidden="true">
              <Play size={18} fill="currentColor" strokeWidth={1.75} />
            </span>
          ) : null}
        </button>
      ) : (
        <div className={joinClassNames(frameClassName, "media-thumbnail__fallback")} aria-label={resolvedUnavailableLabel}>
          <ImageOff size={20} strokeWidth={1.75} aria-hidden="true" />
          <span className="media-thumbnail__status-text">{resolvedUnavailableLabel}</span>
        </div>
      )}

      <MediaSourceLink href={sourceUrl} label={resolvedSourceLabel} />

      {previewOpen && hasImage ? (
        <MediaPreviewDialog
          imageUrl={fullImageUrl}
          alt={alt}
          dialogLabel={dialogLabel}
          entityType={type}
          videoEmbedUrl={hasPlayableVideo ? videoEmbedUrl : ""}
          videoUrl={hasPlayableVideo ? videoUrl : ""}
          sourceUrl={sourceUrl}
          sourceLabel={resolvedSourceLabel}
          onClose={closePreview}
          onImageError={handleImageError}
          onVideoError={handleVideoError}
        />
      ) : null}
    </div>
  );
}
