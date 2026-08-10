import React, { useMemo } from "react";
import { getProductReference } from "../../utils/mediaIdentity";
import ClipboardAction from "./ClipboardAction";
import MediaThumbnail from "./MediaThumbnail";

export default function ProductReferenceCell({
  product,
  productId,
  asset = null,
  loading = false,
  showThumbnail = true,
}) {
  const reference = useMemo(
    () => getProductReference(product, productId),
    [product, productId]
  );
  const hasThumbnailSlot = showThumbnail && Boolean(productId || asset || loading);

  return (
    <div className="product-reference-cell">
      {hasThumbnailSlot ? (
        <MediaThumbnail
          asset={asset}
          entityType="product"
          loading={loading}
          canonicalUrl={asset?.canonical_url || reference.url}
          alt=""
          previewLabel={reference.title}
          sourceLabel="Open product"
          unavailableLabel="Product image pending"
          className="product-reference-cell__thumbnail"
        />
      ) : null}
      <div className="product-reference-cell__body">
        <span className="product-reference-cell__title" title={reference.title}>
          {reference.title}
        </span>
        <div className="product-reference-cell__actions">
          <ClipboardAction
            text={reference.title}
            label="Copy name"
            successLabel="Name copied"
            unavailableLabel="Name unavailable"
          />
          <ClipboardAction
            text={reference.url}
            label="Copy link"
            successLabel="Link copied"
            unavailableLabel="Link unavailable"
          />
        </div>
      </div>
    </div>
  );
}
