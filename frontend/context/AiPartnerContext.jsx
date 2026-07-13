import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from "react";
import { apiPost } from "../hooks/useApi";

const AiPartnerContext = createContext(null);
export const useAiPartner = () => useContext(AiPartnerContext);

function greetingText() {
  let name = "";
  try {
    const u = JSON.parse(localStorage.getItem("auth_user") || "null");
    name = u?.full_name || u?.username || "";
  } catch { /* ignore */ }
  const h = new Date().getHours();
  const greet =
    h < 11 ? "Chào buổi sáng" :
    h < 13 ? "Chào buổi trưa" :
    h < 18 ? "Chào buổi chiều" : "Chào buổi tối";
  return `${greet}${name ? ", " + name : ""}! Mình là Partner. Bạn muốn mình phân tích gì hôm nay?`;
}

const GREETING_MSG = () => ({
  role: "assistant",
  panel: { title: "Partner", answer: greetingText(), reasons: [], top_items: [], next_actions: [] },
});

// Provider giữ TOÀN BỘ state chat ở cấp App -> không bị reset khi chuyển tab (giữ lịch sử).
export function AiPartnerProvider({ children, initialOpen = false }) {
  const [open, setOpen] = useState(() => Boolean(initialOpen));
  const [messages, setMessages] = useState(() => [GREETING_MSG()]);
  const [loading, setLoading] = useState(false);
  const [question, setQuestion] = useState("");
  const sessionId = useRef(crypto.randomUUID()).current;

  const messagesRef = useRef([]);
  useEffect(() => { messagesRef.current = messages; }, [messages]);

  const ask = useCallback(async (message) => {
    const text = String(message ?? "").trim();
    if (!text || loading) return;
    // Lấy context từ câu trả lời gần nhất để BE resolve đại từ ("shop này", "kênh đó"...)
    const lastAnswer = [...messagesRef.current].reverse().find(m => m.role === "assistant" && m.panel?.answer);
    const prevCtx = lastAnswer?.panel?.answer?.slice(0, 200) || "";
    setMessages((p) => [...p, { role: "user", text }]);
    setQuestion("");
    setLoading(true);
    try {
      const data = await apiPost("/ai/chat", { message: text, session_id: sessionId, prev_context: prevCtx });
      setMessages((p) => [...p, { role: "assistant", panel: data }]);
    } catch {
      setMessages((p) => [...p, {
        role: "assistant",
        panel: { title: "Partner", answer: "Chưa trả lời được câu hỏi này. Thử lại giúp mình nhé.", reasons: [], top_items: [], next_actions: [] },
      }]);
    } finally {
      setLoading(false);
    }
  }, [loading]);

  // Phân tích 1 insight (từ Dashboard) -> mở popup + đẩy vào cùng dòng lịch sử chat.
  const analyze = useCallback(async (insight) => {
    setOpen(true);
    const label = insight?.sentence || insight?.title || "Phân tích";
    setMessages((p) => [...p, { role: "user", text: label }]);
    setLoading(true);
    try {
      const data = await apiPost("/ai/analyze", { insight_id: insight?.id, insight });
      setMessages((p) => [...p, { role: "assistant", panel: data }]);
    } catch {
      setMessages((p) => [...p, {
        role: "assistant",
        panel: { title: "Partner", answer: "Chưa phân tích được mục này.", reasons: [], top_items: [], next_actions: [] },
      }]);
    } finally {
      setLoading(false);
    }
  }, []);

  // Phân tích VÌ SAO sản phẩm đang trend (chỉ dựa trên TÊN sản phẩm) -> mở popup
  // + đẩy panel vào lịch sử chat. Không truyền product -> backend tự chọn SP hot nhất.
  const analyzeTrend = useCallback(async (info = {}) => {
    setOpen(true);
    const { product, product_id, shop_name, user_name } = info || {};
    const label = product
      ? `✨ Phân tích trend: ${String(product)}`
      : "✨ Sản phẩm nào đang trend?";
    setMessages((p) => [...p, { role: "user", text: label }]);
    setLoading(true);
    try {
      const data = await apiPost("/ai/analyze-product-trend", { product, product_id, shop_name, user_name });
      setMessages((p) => [...p, { role: "assistant", panel: data }]);
    } catch {
      setMessages((p) => [...p, {
        role: "assistant",
        panel: { title: "Partner", answer: "Chưa phân tích được trend sản phẩm này.", reasons: [], top_items: [], next_actions: [] },
      }]);
    } finally {
      setLoading(false);
    }
  }, []);

  const clearChat = useCallback(() => setMessages([GREETING_MSG()]), []);

  return (
    <AiPartnerContext.Provider
      value={{ open, setOpen, messages, loading, question, setQuestion, ask, analyze, analyzeTrend, clearChat }}
    >
      {children}
    </AiPartnerContext.Provider>
  );
}
