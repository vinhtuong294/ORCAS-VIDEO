import { UI_COLORS } from "./semanticColors";

export const formatDayOnly = (dateStr) => (dateStr ? dateStr.split("-")[2] : "");

export const getDecisionUI = (decision, bottleneck) => {
  switch (decision) {
    case "WARNING_UNDER_UPLOADED":
      return { text: "REVIEW", className: "decision-warning" };
    case "PENDING":
      return { text: "PENDING", className: "decision-pending" };
    case "ITERATE_MORE_VIDEO":
      return { text: "ITERATE", className: "decision-iterate" };
    case "CONTINUE_UP_VIDEO":
      return { text: "SCALE", className: "decision-push" };
    case "STOP_UP_VIDEO":
      return { text: "STOP", className: "decision-stop" };
    case "TEST_BY_MAX_VIEW":
      return { text: "TEST", className: "decision-test" };
    case "PUSH_NO_UPLOAD":
      return { text: "ACT NOW", className: "decision-push-paused" };
    case "ORGANIC_ORDERS":
      return { text: "IGNORED", className: "decision-organic" };
    case "STOPPED_PUSHING":
      return { text: "PAUSED", className: "decision-stopped" };
    case "DORMANT_OLD_VIDEO":
      return { text: "Đã nguội", className: "decision-dormant" };
    default:
      return { text: decision || "N/A", className: "decision-default" };
  }
};

// Confidence (SPEC mục 7): {low, medium, high}
export const getConfidenceUI = (c) => {
  switch (c) {
    case "high":
      return { text: "HIGH", color: UI_COLORS.success };
    case "medium":
      return { text: "MED", color: UI_COLORS.warning };
    default:
      return { text: "LOW", color: UI_COLORS.neutral };
  }
};

// Điểm nghẽn (SPEC mục 6.2): {content, product, offer, scale}
export const getBottleneckUI = (s) => {
  switch (s) {
    case "content":
      return { text: "CONTENT", color: UI_COLORS.warning };
    case "product":
      return { text: "PRODUCT", color: UI_COLORS.purple };
    case "offer":
      return { text: "OFFER", color: UI_COLORS.primary };
    case "scale":
      return { text: "SCALE", color: UI_COLORS.success };
    default:
      return { text: s || "-", color: UI_COLORS.neutral };
  }
};

export const fmtPct = (x) => (x == null ? "-" : `${(x * 100).toFixed(2)}%`);
