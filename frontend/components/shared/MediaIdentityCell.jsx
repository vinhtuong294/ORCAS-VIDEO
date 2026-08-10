import React from "react";
import { ExternalLink } from "lucide-react";
import { getMediaIdentityTitle } from "../../utils/mediaIdentity";
import { EntityAnalyticsAction } from "../analytics/EntityAnalyticsDrawer";
import MediaThumbnail from "./MediaThumbnail";

function joinClassNames(...classNames) {
  return classNames.filter(Boolean).join(" ");
}

export default function MediaIdentityCell({
  asset = null,
  className = "",
  entityId,
  entityType,
  extraActions = null,
  loading = false,
  onViewAnalytics = null,
  title,
  unavailableLabel,
}) {
  const normalizedType = entityType === "video" ? "video" : "product";
  const normalizedId = String(entityId || "").trim();
  const displayTitle = getMediaIdentityTitle(title, normalizedId, normalizedType);
  const canonicalUrl = asset?.canonical_url || "";
  const sourceLabel = normalizedType === "video" ? "Open TikTok" : "Open product";
  const sourceTitle = normalizedType === "video" ? "Open TikTok video" : "Open product page";

  return (
    <div
      className={joinClassNames(
        "media-identity-cell",
        `media-identity-cell--${normalizedType}`,
        className
      )}
    >
      <MediaThumbnail
        asset={asset}
        entityType={normalizedType}
        loading={loading}
        alt=""
        previewLabel={displayTitle}
        sourceLabel={sourceLabel}
        unavailableLabel={
          unavailableLabel ||
          (normalizedType === "video" ? "No video cover" : "No catalog image")
        }
      />
      <div className="media-identity-cell__body">
        <span className="media-identity-cell__title" title={displayTitle}>
          {displayTitle}
        </span>
        <div className="media-identity-cell__meta">
          {normalizedId ? (
            canonicalUrl ? (
              <a
                className="media-identity-cell__source"
                href={canonicalUrl}
                target="_blank"
                rel="noopener noreferrer"
                referrerPolicy="no-referrer"
                title={sourceTitle}
                aria-label={`${sourceTitle}: ${normalizedId}`}
              >
                <span className="media-identity-cell__id-text">{normalizedId}</span>
                <ExternalLink size={11} strokeWidth={2} aria-hidden="true" />
              </a>
            ) : (
              <span className="media-identity-cell__id" title={normalizedId}>
                {normalizedId}
              </span>
            )
          ) : null}
          {onViewAnalytics ? (
            <EntityAnalyticsAction
              entityType={normalizedType}
              onClick={onViewAnalytics}
            />
          ) : null}
          {extraActions}
        </div>
      </div>
    </div>
  );
}
