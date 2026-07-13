import React, { useEffect, useRef, useMemo, useState, useCallback } from "react";
import { useAiPartner } from "../context/AiPartnerContext";

const PARTNER_BUTTON_WIDTH = 92;
const PARTNER_BUTTON_HEIGHT = 46;
const PARTNER_POSITION_KEY = "orcas_ai_partner_position_v1";
const PARTNER_EDGE_MARGIN = 8;
const PARTNER_MOBILE_BOTTOM_OFFSET = 112;
const PARTNER_DRAG_THRESHOLD = 5;

function viewportSize() {
  if (typeof window === "undefined") return { width: 390, height: 844 };
  return { width: window.innerWidth, height: window.innerHeight };
}

function clampPartnerPos(pos, width, height) {
  const maxX = Math.max(PARTNER_EDGE_MARGIN, width - PARTNER_BUTTON_WIDTH - PARTNER_EDGE_MARGIN);
  const maxY = Math.max(PARTNER_EDGE_MARGIN, height - PARTNER_BUTTON_HEIGHT - PARTNER_EDGE_MARGIN);
  return {
    x: Math.max(PARTNER_EDGE_MARGIN, Math.min(maxX, Number(pos?.x) || PARTNER_EDGE_MARGIN)),
    y: Math.max(PARTNER_EDGE_MARGIN, Math.min(maxY, Number(pos?.y) || PARTNER_EDGE_MARGIN)),
  };
}

function defaultPartnerPos(width, height) {
  const isMobile = width <= 768;
  return clampPartnerPos({
    x: width - (isMobile ? 16 : 22) - PARTNER_BUTTON_WIDTH,
    y: isMobile
      ? height - PARTNER_MOBILE_BOTTOM_OFFSET - PARTNER_BUTTON_HEIGHT
      : height - 22 - PARTNER_BUTTON_HEIGHT,
  }, width, height);
}

function popupSize(width, height) {
  const isMobile = width <= 768;
  return {
    width: isMobile ? Math.max(280, width - 24) : Math.min(430, width - 32),
    height: isMobile ? Math.max(320, Math.min(560, height - 150)) : Math.min(620, height - 100),
  };
}

function clampPopupPos(pos, width, height, popupW, popupH) {
  const maxX = Math.max(PARTNER_EDGE_MARGIN, width - popupW - PARTNER_EDGE_MARGIN);
  const maxY = Math.max(PARTNER_EDGE_MARGIN, height - popupH - PARTNER_EDGE_MARGIN);
  return {
    x: Math.max(PARTNER_EDGE_MARGIN, Math.min(maxX, Number(pos?.x) || PARTNER_EDGE_MARGIN)),
    y: Math.max(PARTNER_EDGE_MARGIN, Math.min(maxY, Number(pos?.y) || PARTNER_EDGE_MARGIN)),
  };
}

function defaultPopupPos(buttonPos, width, height, popupW, popupH) {
  const isMobile = width <= 768;
  return clampPopupPos({
    x: isMobile ? 12 : buttonPos.x + PARTNER_BUTTON_WIDTH - popupW,
    y: isMobile ? Math.max(72, height - popupH - 92) : buttonPos.y - popupH - 10,
  }, width, height, popupW, popupH);
}

function readPartnerPos(width, height) {
  try {
    const raw = localStorage.getItem(PARTNER_POSITION_KEY);
    if (raw) return clampPartnerPos(JSON.parse(raw), width, height);
  } catch { /* ignore stored position issues */ }
  return defaultPartnerPos(width, height);
}

function savePartnerPos(pos) {
  try {
    localStorage.setItem(PARTNER_POSITION_KEY, JSON.stringify(pos));
  } catch { /* ignore storage issues */ }
}

const DEFAULT_CHIPS = [
  "Store nào đang mạnh nhất?",
  "Có shop nào đang tụt đơn từ video không?",
  "Người bán nào đang dẫn đầu về đơn từ video?",
];

const SOURCE_LABELS = {
  product_name: "Tên sản phẩm",
  video_hashtag: "Hashtag video",
  catalog_ai: "Knowledge AI",
};

const MATCH_LABELS = {
  exact: "Exact",
  typo: "Sai chính tả",
  typo_fuzzy: "Gần đúng",
  semantic: "Gần nghĩa",
  ai_inferred: "AI suy luận",
};

const CONFIDENCE_LABELS = {
  high: "Cao",
  medium: "Vừa",
  low: "Thấp",
};

function MiniBadge({ children, tone = "neutral" }) {
  const colors = {
    green: ["rgba(34,197,94,0.12)", "rgba(34,197,94,0.35)", "#22c55e"],
    blue: ["rgba(59,130,246,0.12)", "rgba(59,130,246,0.35)", "#60a5fa"],
    amber: ["rgba(245,158,11,0.12)", "rgba(245,158,11,0.35)", "#f59e0b"],
    purple: ["rgba(139,92,246,0.12)", "rgba(139,92,246,0.35)", "#a78bfa"],
    neutral: ["rgba(148,163,184,0.10)", "rgba(148,163,184,0.22)", "var(--color-text-light)"],
  };
  const [bg, border, color] = colors[tone] || colors.neutral;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", border: `1px solid ${border}`, background: bg, color, borderRadius: 999, padding: "2px 7px", fontSize: 10.5, fontWeight: 800, lineHeight: 1.4, whiteSpace: "nowrap" }}>
      {children}
    </span>
  );
}

function labelFrom(map, value, fallback = "") {
  const key = String(value || "").trim();
  return map[key] || key || fallback;
}

function PanelMessage({ panel }) {
  const p = panel || {};
  const q = p.data_quality || {};
  const meta = q.latest_report_date
    ? `Dữ liệu mới nhất: ${q.latest_report_date}${q.is_data_stale ? " (chưa phải hôm nay)" : ""}`
    : null;
  const matches = Array.isArray(p.keyword_analysis?.matches) ? p.keyword_analysis.matches : [];
  const topHashtags = Array.isArray(p.top_hashtags) ? p.top_hashtags : [];
  const isTrendPanel = p.analysis_mode === "us_trend_keyword_intelligence" || matches.length > 0;
  const productName = p.product_display_name || p.keyword_analysis?.product_name || p.feedback_target?.product || "";

  const nextActionsBlock = p.next_actions?.length > 0 ? (
    <div style={{ marginTop: 10 }}>
      <div style={{ fontSize: 12, fontWeight: 900, color: "var(--color-text)", marginBottom: 6 }}>Gợi ý tiếp theo:</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        {p.next_actions.slice(0, 4).map((action, i) => (
          <div key={i} style={{ fontSize: 12, color: "var(--color-text-light)", lineHeight: 1.4 }}>
            {i + 1}. {action}
          </div>
        ))}
      </div>
    </div>
  ) : null;

  if (isTrendPanel) {
    return (
      <div style={{ border: "1px solid var(--color-border-light)", borderRadius: 12, padding: 12, background: "var(--chat-message-bg)", alignSelf: "flex-start", width: "100%" }}>
        <div style={{ fontSize: 14, lineHeight: 1.35, fontWeight: 900, color: "var(--color-text)", marginBottom: 8, overflowWrap: "anywhere" }}>{p.title || "✨ Phân tích keyword trend Mỹ"}</div>
        {productName && (
          <div style={{ border: "1px solid rgba(148,163,184,0.18)", borderRadius: 8, padding: "8px 10px", background: "rgba(148,163,184,0.07)", marginBottom: 8 }}>
            <div style={{ fontSize: 10.5, color: "var(--color-text-light)", fontWeight: 900, marginBottom: 3, textTransform: "uppercase" }}>Sản phẩm</div>
            <div style={{ fontSize: 12.5, lineHeight: 1.45, color: "var(--color-text)", fontWeight: 800, overflowWrap: "anywhere", wordBreak: "break-word" }}>
              {productName}
            </div>
          </div>
        )}
        {meta && <div style={{ fontSize: 11, color: q.is_data_stale ? "#fb923c" : "var(--color-text-light)", marginBottom: 6 }}>{meta}</div>}
        <div style={{ fontSize: 13, lineHeight: 1.55, color: "var(--color-text)", whiteSpace: "pre-wrap" }}>
          {p.answer || "Chưa có kết luận rõ cho sản phẩm này."}
        </div>

        {matches.length > 0 ? (
          <div style={{ marginTop: 10, display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ fontSize: 12, fontWeight: 900, color: "var(--color-text)" }}>Keyword bắt được:</div>
            {matches.slice(0, 5).map((item, i) => {
              const confidence = labelFrom(CONFIDENCE_LABELS, item.confidence_label, "Vừa");
              const source = labelFrom(SOURCE_LABELS, item.source, "Tên sản phẩm");
              const matchType = labelFrom(MATCH_LABELS, item.match_type, "Match");
              const score = Number(item.overall_score);
              return (
                <div key={`${item.keyword || i}-${item.matched_text || i}`} style={{ border: "1px solid rgba(148,163,184,0.16)", borderRadius: 8, padding: "8px 9px", background: "var(--chat-popup-bg)" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "flex-start" }}>
                    <div style={{ minWidth: 0, fontSize: 12.5, lineHeight: 1.35, color: "var(--color-text)", fontWeight: 900, overflowWrap: "anywhere" }}>
                      <span style={{ color: "#22c55e" }}>{item.matched_text || item.matched_keyword}</span>
                      <span style={{ color: "var(--color-text-light)" }}> → </span>
                      <span>{item.keyword}</span>
                    </div>
                    {Number.isFinite(score) && (
                      <span style={{ flex: "0 0 auto", color: "#22c55e", fontSize: 11, fontWeight: 900 }}>
                        {score.toFixed(2)}
                      </span>
                    )}
                  </div>
                  <div style={{ marginTop: 4, fontSize: 11.5, color: "var(--color-text-light)", lineHeight: 1.4, overflowWrap: "anywhere" }}>
                    {item.group}{item.season ? ` · ${item.season}` : ""}
                  </div>
                  <div style={{ marginTop: 6, display: "flex", flexWrap: "wrap", gap: 5 }}>
                    <MiniBadge tone={item.source === "product_name" ? "green" : "blue"}>{source}</MiniBadge>
                    <MiniBadge tone={item.match_type === "exact" ? "green" : item.match_type?.includes("typo") ? "amber" : "purple"}>{matchType}</MiniBadge>
                    <MiniBadge tone={item.confidence_label === "high" ? "green" : "neutral"}>Độ tin cậy: {confidence}</MiniBadge>
                    {item.freshness_label && <MiniBadge tone="neutral">{item.freshness_label}</MiniBadge>}
                  </div>
                  {item.spelling_note && (
                    <div style={{ marginTop: 6, fontSize: 11.5, color: "#f59e0b", lineHeight: 1.4 }}>
                      {item.spelling_note}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        ) : (
          <div style={{ marginTop: 10, border: "1px solid rgba(148,163,184,0.16)", borderRadius: 8, padding: "8px 9px", color: "var(--color-text-light)", fontSize: 12.5, lineHeight: 1.45 }}>
            Chưa thấy keyword trend Mỹ đủ rõ trong tên sản phẩm hoặc hashtag hỗ trợ.
          </div>
        )}

        {topHashtags.length > 0 && (
          <div style={{ marginTop: 10 }}>
            <div style={{ fontSize: 12, fontWeight: 900, color: "var(--color-text)", marginBottom: 6 }}>Hashtag hỗ trợ:</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {topHashtags.slice(0, 5).map((item) => (
                <MiniBadge key={item.tag} tone="blue">#{item.tag}</MiniBadge>
              ))}
            </div>
          </div>
        )}

        {nextActionsBlock}
      </div>
    );
  }

  return (
    <div style={{ border: "1px solid var(--color-border-light)", borderRadius: 12, padding: 12, background: "var(--chat-message-bg)", alignSelf: "flex-start", width: "100%" }}>
      {p.title && <div style={{ fontSize: 14, lineHeight: 1.35, fontWeight: 900, color: "var(--color-text)", marginBottom: 6, overflowWrap: "anywhere" }}>{p.title}</div>}
      {meta && <div style={{ fontSize: 11, color: q.is_data_stale ? "#fb923c" : "var(--color-text-light)", marginBottom: 6 }}>{meta}</div>}
      <div style={{ fontSize: 13, lineHeight: 1.55, color: "var(--color-text)", whiteSpace: "pre-wrap" }}>
        {p.answer || "…"}
      </div>
      {p.reasons?.length > 0 && (
        <ul style={{ margin: "8px 0 0", paddingLeft: 18, fontSize: 12.5, color: "var(--color-text-light)" }}>
          {p.reasons.map((r, i) => <li key={i} style={{ marginBottom: 3 }}>{r}</li>)}
        </ul>
      )}
      {p.top_items?.length > 0 && (
        <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 4 }}>
          {p.top_items.map((it, i) => (
            <div key={i} style={{ display: "flex", justifyContent: "space-between", gap: 8, fontSize: 12 }}>
              <span style={{ color: "var(--color-text)", minWidth: 0, overflowWrap: "anywhere" }}>{it.name}</span>
              <span style={{ color: "#22c55e", fontWeight: 700, textAlign: "right", overflowWrap: "anywhere" }}>{it.value}</span>
            </div>
          ))}
        </div>
      )}
      {nextActionsBlock}
    </div>
  );
}

export default function AiPartnerWidget() {
  const ai = useAiPartner();
  const scrollRef = useRef(null);
  const chipScrollRef = useRef(null);
  const chipDragRef = useRef({ active: false, startX: 0, scrollLeft: 0, moved: false });
  const suppressChipClick = useRef(false);

  // --- Drag state ---
  const [viewport, setViewport] = useState(() => viewportSize());
  const [pos, setPos] = useState(() => {
    const size = viewportSize();
    return readPartnerPos(size.width, size.height);
  });
  const { width: popupW, height: popupH } = popupSize(viewport.width, viewport.height);
  const [popupPos, setPopupPos] = useState(() => {
    const size = viewportSize();
    const partnerPos = readPartnerPos(size.width, size.height);
    const initialPopupSize = popupSize(size.width, size.height);
    return defaultPopupPos(partnerPos, size.width, size.height, initialPopupSize.width, initialPopupSize.height);
  });
  const dragging = useRef(false);
  const pointerId = useRef(null);
  const dragOffset = useRef({ x: 0, y: 0 });
  const dragStart = useRef({ x: 0, y: 0 });
  const hasDragged = useRef(false);
  const popupDrag = useRef({ active: false, pointerId: null, startX: 0, startY: 0, startPos: { x: 0, y: 0 }, moved: false });
  const wasOpen = useRef(false);

  const onPointerDown = useCallback((e) => {
    if (typeof e.button === "number" && e.button !== 0) return;
    dragging.current = true;
    pointerId.current = e.pointerId;
    hasDragged.current = false;
    dragStart.current = { x: e.clientX, y: e.clientY };
    dragOffset.current = { x: e.clientX - pos.x, y: e.clientY - pos.y };
    e.currentTarget.setPointerCapture?.(e.pointerId);
    e.preventDefault();
  }, [pos]);

  const onPointerMove = useCallback((e) => {
    if (!dragging.current || e.pointerId !== pointerId.current) return;
    const dx = Math.abs(e.clientX - dragStart.current.x);
    const dy = Math.abs(e.clientY - dragStart.current.y);
    if (dx > PARTNER_DRAG_THRESHOLD || dy > PARTNER_DRAG_THRESHOLD) {
      hasDragged.current = true;
    }
    setPos(clampPartnerPos({
      x: e.clientX - dragOffset.current.x,
      y: e.clientY - dragOffset.current.y,
    }, viewport.width, viewport.height));
    e.preventDefault();
  }, [viewport]);

  const onPointerUp = useCallback((e) => {
    if (!dragging.current || e.pointerId !== pointerId.current) return;
    const wasDragged = hasDragged.current;
    dragging.current = false;
    pointerId.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    setPos((current) => {
      const next = clampPartnerPos(current, viewport.width, viewport.height);
      savePartnerPos(next);
      return next;
    });
    if (!wasDragged) ai?.setOpen?.((current) => !current);
    e.preventDefault();
  }, [ai, viewport]);

  const onPointerCancel = useCallback((e) => {
    if (e.pointerId !== pointerId.current) return;
    dragging.current = false;
    pointerId.current = null;
  }, []);

  const shouldSkipPopupDrag = useCallback((target, pointerType) => {
    if (!(target instanceof Element)) return true;
    if (target.closest("button,input,textarea,select,a,[data-no-popup-drag='true']")) return true;
    if (pointerType !== "mouse" && target.closest("[data-chat-scroll='true']")) return true;
    return false;
  }, []);

  const onPopupPointerDown = useCallback((e) => {
    if (!ai?.open) return;
    if (typeof e.button === "number" && e.button !== 0) return;
    if (shouldSkipPopupDrag(e.target, e.pointerType)) return;
    popupDrag.current = {
      active: true,
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      startPos: popupPos,
      moved: false,
    };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  }, [ai?.open, popupPos, shouldSkipPopupDrag]);

  const onPopupPointerMove = useCallback((e) => {
    const drag = popupDrag.current;
    if (!drag.active || e.pointerId !== drag.pointerId) return;
    const dx = e.clientX - drag.startX;
    const dy = e.clientY - drag.startY;
    if (Math.abs(dx) > PARTNER_DRAG_THRESHOLD || Math.abs(dy) > PARTNER_DRAG_THRESHOLD) {
      drag.moved = true;
    }
    if (!drag.moved) return;
    setPopupPos(clampPopupPos({
      x: drag.startPos.x + dx,
      y: drag.startPos.y + dy,
    }, viewport.width, viewport.height, popupW, popupH));
    e.preventDefault();
  }, [popupH, popupW, viewport.height, viewport.width]);

  const onPopupPointerUp = useCallback((e) => {
    const drag = popupDrag.current;
    if (!drag.active || e.pointerId !== drag.pointerId) return;
    popupDrag.current = { active: false, pointerId: null, startX: 0, startY: 0, startPos: { x: 0, y: 0 }, moved: false };
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    if (drag.moved) e.preventDefault();
  }, []);

  const onPopupPointerCancel = useCallback((e) => {
    if (e.pointerId !== popupDrag.current.pointerId) return;
    popupDrag.current = { active: false, pointerId: null, startX: 0, startY: 0, startPos: { x: 0, y: 0 }, moved: false };
  }, []);

  const onChipPointerDown = useCallback((e) => {
    suppressChipClick.current = false;
    if (e.pointerType !== "mouse") return;
    if (typeof e.button === "number" && e.button !== 0) return;
    const el = chipScrollRef.current;
    if (!el) return;
    chipDragRef.current = {
      active: true,
      startX: e.clientX,
      scrollLeft: el.scrollLeft,
      moved: false,
    };
  }, []);

  const onChipPointerMove = useCallback((e) => {
    const el = chipScrollRef.current;
    const drag = chipDragRef.current;
    if (!el || !drag.active) return;
    const dx = e.clientX - drag.startX;
    if (Math.abs(dx) > 3) {
      drag.moved = true;
      suppressChipClick.current = true;
      el.scrollLeft = drag.scrollLeft - dx;
      e.preventDefault();
    }
  }, []);

  const finishChipDrag = useCallback(() => {
    const moved = chipDragRef.current.moved;
    chipDragRef.current.active = false;
    if (moved) {
      window.setTimeout(() => {
        suppressChipClick.current = false;
      }, 0);
    } else {
      suppressChipClick.current = false;
    }
  }, []);

  const endChipDrag = useCallback(() => {
    finishChipDrag();
  }, [finishChipDrag]);

  const onChipClickCapture = useCallback((e) => {
    if (!suppressChipClick.current) return;
    e.preventDefault();
    e.stopPropagation();
    suppressChipClick.current = false;
  }, []);

  useEffect(() => {
    window.addEventListener("pointerup", finishChipDrag);
    window.addEventListener("pointercancel", finishChipDrag);
    return () => {
      window.removeEventListener("pointerup", finishChipDrag);
      window.removeEventListener("pointercancel", finishChipDrag);
    };
  }, [finishChipDrag]);

  useEffect(() => {
    const updateViewport = () => {
      const size = viewportSize();
      setViewport(size);
      setPos((current) => clampPartnerPos(current, size.width, size.height));
      const nextPopupSize = popupSize(size.width, size.height);
      setPopupPos((current) => clampPopupPos(current, size.width, size.height, nextPopupSize.width, nextPopupSize.height));
    };
    window.addEventListener("resize", updateViewport);
    return () => window.removeEventListener("resize", updateViewport);
  }, []);

  useEffect(() => {
    if (ai?.open && !wasOpen.current) {
      setPopupPos(defaultPopupPos(pos, viewport.width, viewport.height, popupW, popupH));
    }
    wasOpen.current = Boolean(ai?.open);
  }, [ai?.open, popupH, popupW, pos, viewport.height, viewport.width]);

  useEffect(() => {
    scrollRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [ai?.messages, ai?.loading, ai?.open]);

  const chips = useMemo(() => {
    const last = [...(ai?.messages || [])].reverse()
      .find((m) => m.role === "assistant" && m.panel?.suggestions?.length)?.panel?.suggestions;
    return (last?.length ? last : DEFAULT_CHIPS).slice(0, 3);
  }, [ai?.messages]);

  if (!ai) return null;
  const { open, messages, loading, question, setQuestion, ask, analyzeTrend, clearChat } = ai;

  // Tính vị trí popup: ưu tiên mở lên trên + sang trái cho khỏi bị cắt
  const popupLeft = popupPos.x;
  const popupTop = popupPos.y;
  const partnerButtonPosition = { left: pos.x, top: pos.y };

  return (
    <>
      {/* Nút nổi — kéo thả được */}
      {!open && (
      <button
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerCancel}
        title="Partner"
        aria-label="AI Partner"
        style={{
          position: "fixed", ...partnerButtonPosition, zIndex: 1100,
          height: PARTNER_BUTTON_HEIGHT,
          padding: "0 14px",
          width: PARTNER_BUTTON_WIDTH,
          borderRadius: 16,
          border: "none",
          cursor: "grab",
          background: "linear-gradient(135deg,#4f46e5,#06b6d4)", color: "#fff",
          fontWeight: 800, fontSize: 12.5, letterSpacing: "0.01em", lineHeight: 1,
          boxShadow: "0 8px 28px rgba(79,70,229,0.5)",
          display: "flex", alignItems: "center", justifyContent: "center", gap: 7,
          whiteSpace: "nowrap",
          userSelect: "none",
          touchAction: "none",
          WebkitTapHighlightColor: "transparent",
        }}
      >
        AI Partner
      </button>
      )}

      {/* Cửa sổ chat popup — theo vị trí nút */}
      {open && (
        <div
          onPointerDown={onPopupPointerDown}
          onPointerMove={onPopupPointerMove}
          onPointerUp={onPopupPointerUp}
          onPointerCancel={onPopupPointerCancel}
          style={{
            position: "fixed", left: popupLeft, top: popupTop, zIndex: 1100,
            width: popupW, height: popupH,
            display: "flex", flexDirection: "column",
            background: "var(--chat-popup-bg)", border: "1px solid var(--color-border)",
            borderRadius: 16, boxShadow: "0 24px 60px rgba(0,0,0,0.5)", overflow: "hidden",
            cursor: "grab",
            userSelect: "none",
          }}
        >
          {/* Header */}
          <div style={{ padding: "13px 16px", borderBottom: "1px solid var(--color-border-light)", background: "var(--chat-popup-bg)", display: "flex", alignItems: "center", justifyContent: "space-between", cursor: "grab" }}>
            <div>
              <div style={{ fontSize: 13, fontWeight: 900, color: "var(--color-text)" }}>Partner</div>
              <div style={{ fontSize: 11, color: "var(--color-text-light)" }}>{loading ? "Đang phân tích…" : "Operational analyst"}</div>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button onClick={clearChat} title="New chat" style={{ border: "1px solid var(--color-border-light)", background: "transparent", color: "var(--color-text-light)", borderRadius: 8, padding: "4px 8px", cursor: "pointer", fontSize: 12 }}>New Chat</button>
              <button
                onClick={() => ai.setOpen(false)}
                title="Đóng"
                aria-label="Close AI Partner"
                style={{
                  width: 28,
                  height: 28,
                  position: "relative",
                  border: "none",
                  background: "transparent",
                  color: "var(--color-text)",
                  borderRadius: 0,
                  cursor: "pointer",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  opacity: 0.85,
                }}
              >
                <span
                  aria-hidden="true"
                  style={{
                    position: "absolute",
                    width: 13,
                    height: 2,
                    borderRadius: 999,
                    background: "currentColor",
                    transform: "rotate(45deg)",
                  }}
                />
                <span
                  aria-hidden="true"
                  style={{
                    position: "absolute",
                    width: 13,
                    height: 2,
                    borderRadius: 999,
                    background: "currentColor",
                    transform: "rotate(-45deg)",
                  }}
                />
              </button>
            </div>
          </div>

          {/* Messages */}
          <div data-chat-scroll="true" style={{ flex: 1, overflowY: "auto", padding: 14, display: "flex", flexDirection: "column", gap: 12, minHeight: 0, background: "var(--chat-popup-bg)" }}>
            {messages.map((m, i) =>
              m.role === "user" ? (
                <div key={i} style={{ alignSelf: "flex-end", maxWidth: "90%", borderRadius: 12, padding: "9px 12px", background: "linear-gradient(135deg,#4f46e5,#7c3aed)", color: "#fff", fontSize: 12.5, fontWeight: 700, lineHeight: 1.4, overflowWrap: "anywhere", wordBreak: "break-word", whiteSpace: "pre-wrap" }}>
                  {m.text}
                </div>
              ) : (
                <PanelMessage key={i} panel={m.panel} />
              )
            )}
            {loading && (
              <div style={{ alignSelf: "flex-start", border: "1px solid var(--color-border-light)", borderRadius: 12, padding: "9px 12px", color: "var(--color-text-light)", fontSize: 12, background: "var(--chat-message-bg)" }}>
                Partner đang phân tích…
              </div>
            )}
            <div ref={scrollRef} />
          </div>

          {/* Suggestion chips */}
          <div
            className="ai-partner-chip-scroll"
            data-no-popup-drag="true"
            ref={chipScrollRef}
            onPointerDown={onChipPointerDown}
            onPointerMove={onChipPointerMove}
            onPointerUp={endChipDrag}
            onPointerCancel={endChipDrag}
            onClickCapture={onChipClickCapture}
            style={{
              display: "flex",
              flexWrap: "nowrap",
              gap: 6,
              padding: "0 14px 8px",
              overflowX: "auto",
              overflowY: "hidden",
              scrollbarWidth: "thin",
              background: "var(--chat-popup-bg)",
              cursor: "grab",
              touchAction: "pan-x",
              overscrollBehaviorX: "contain",
              WebkitOverflowScrolling: "touch",
            }}
          >
            {/* Chip phân tích trend (tách riêng: gọi analyzeTrend, không phải ask) */}
            <button onClick={() => analyzeTrend && analyzeTrend()} disabled={loading}
              style={{ flex: "0 0 auto", maxWidth: 190, border: "1px solid rgba(34,197,94,0.30)", background: "rgba(34,197,94,0.08)", color: "#22c55e", borderRadius: 999, padding: "4px 9px", fontSize: 11, lineHeight: 1.25, fontWeight: 700, cursor: "pointer", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              ✨ Sản phẩm nào đang trend?
            </button>
            {chips.map((q) => (
              <button key={q} onClick={() => ask(q)} disabled={loading}
                style={{ flex: "0 0 auto", maxWidth: 190, border: "1px solid rgba(99,102,241,0.18)", background: "rgba(99,102,241,0.06)", color: "#6366f1", borderRadius: 999, padding: "4px 9px", fontSize: 11, lineHeight: 1.25, fontWeight: 700, cursor: "pointer", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                {q}
              </button>
            ))}
          </div>

          {/* Input */}
          <form data-no-popup-drag="true" onSubmit={(e) => { e.preventDefault(); ask(question); }} style={{ display: "flex", gap: 8, padding: "0 14px 14px", background: "var(--chat-popup-bg)" }}>
            <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Hỏi Partner..." className="input" style={{ flex: 1, minWidth: 0, background: "var(--chat-input-bg)" }} />
            <button type="submit" disabled={loading} style={{ width: 42, border: "none", borderRadius: 10, background: "#6d5dfc", color: "#fff", fontWeight: 900, cursor: "pointer" }}>GO</button>
          </form>
        </div>
      )}
    </>
  );
}
