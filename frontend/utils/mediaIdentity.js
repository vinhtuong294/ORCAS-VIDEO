export function getMediaIdentityTitle(title, entityId, entityType = "product") {
  const normalizedType = entityType === "video" ? "video" : "product";
  const normalizedId = String(entityId || "").trim();
  const rawTitle = String(title || "").trim();

  if (!rawTitle) {
    return normalizedId
      ? `${normalizedType === "video" ? "Video" : "Product"} ${normalizedId}`
      : normalizedType === "video"
        ? "Video"
        : "Product";
  }

  const duplicatedIdSuffix = normalizedId ? `(${normalizedId})` : "";
  if (duplicatedIdSuffix && rawTitle.endsWith(duplicatedIdSuffix)) {
    return rawTitle.slice(0, -duplicatedIdSuffix.length).trimEnd() || rawTitle;
  }

  return rawTitle;
}

const PRODUCT_ID_PATTERN = /^[0-9]+$/;
const TRAILING_PRODUCT_ID_PATTERN = /\(([0-9]+)\)[^()]*$/;

export function getProductReference(product, productId = "") {
  const rawProduct = String(product || "").trim();
  const explicitId = String(productId || "").trim();
  const suffixMatch = rawProduct.match(TRAILING_PRODUCT_ID_PATTERN);
  const suffixId = suffixMatch?.[1] || "";
  const entityId = PRODUCT_ID_PATTERN.test(explicitId)
    ? explicitId
    : suffixId;
  const suffixStart = suffixMatch?.index;
  const titleWithoutSuffix = Number.isInteger(suffixStart)
    ? rawProduct.slice(0, suffixStart).trimEnd()
    : rawProduct;
  const title = getMediaIdentityTitle(
    titleWithoutSuffix || rawProduct,
    entityId,
    "product"
  );

  return {
    entityId,
    title,
    url: entityId ? `https://shop.tiktok.com/us/pdp/${entityId}` : "",
  };
}

export function getMediaEntityTitle(entity, entityType, entityId) {
  const source = entity || {};
  const normalizedType = entityType === "video" ? "video" : "product";
  const candidate = normalizedType === "video"
    ? source.video_title ??
      source.title ??
      source.video_info ??
      source.entity_name ??
      source.name
    : source.product_name ??
      source.product ??
      source.display_name ??
      source.entity_name ??
      source.name;

  return getMediaIdentityTitle(candidate, entityId, normalizedType);
}
