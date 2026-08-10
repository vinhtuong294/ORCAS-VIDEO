import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiBlob, apiFetch } from "../hooks/useApi";
import {
  announceMediaRetry,
  CAPTCHA_REQUIRED_EVENT,
} from "../utils/captchaEvents";

const IDLE_STATUS = Object.freeze({
  status: "idle",
  required: false,
  solved: false,
});

const MAX_CAPTURE_POINTS = 600;
const MAX_REPLAY_POINTS = 36;

function clampUnit(value) {
  return Math.max(0, Math.min(1, value));
}

function recordPointerPoint(points, point, force = false) {
  const previous = points[points.length - 1];
  const distance = previous
    ? Math.hypot(point.x - previous.x, point.y - previous.y)
    : Number.POSITIVE_INFINITY;
  if (!force && distance < 0.0015) return;
  if (force && previous && distance < 0.0001) {
    points[points.length - 1] = point;
    return;
  }
  if (points.length < MAX_CAPTURE_POINTS) points.push(point);
  else points[points.length - 1] = point;
}

function resamplePointerPath(points, maxPoints = MAX_REPLAY_POINTS) {
  if (points.length <= maxPoints) return points;

  const cumulative = [0];
  for (let index = 1; index < points.length; index += 1) {
    const previous = points[index - 1];
    const current = points[index];
    cumulative.push(
      cumulative[index - 1] + Math.hypot(current.x - previous.x, current.y - previous.y),
    );
  }

  const totalLength = cumulative[cumulative.length - 1];
  if (!totalLength) return [points[0], points[points.length - 1]];

  const sampled = [points[0]];
  let segmentIndex = 1;
  for (let sampleIndex = 1; sampleIndex < maxPoints - 1; sampleIndex += 1) {
    const targetLength = (totalLength * sampleIndex) / (maxPoints - 1);
    while (
      segmentIndex < cumulative.length - 1
      && cumulative[segmentIndex] < targetLength
    ) {
      segmentIndex += 1;
    }
    const segmentStartLength = cumulative[segmentIndex - 1];
    const segmentEndLength = cumulative[segmentIndex];
    const segmentLength = segmentEndLength - segmentStartLength;
    const ratio = segmentLength
      ? (targetLength - segmentStartLength) / segmentLength
      : 0;
    const start = points[segmentIndex - 1];
    const end = points[segmentIndex];
    sampled.push({
      x: start.x + ((end.x - start.x) * ratio),
      y: start.y + ((end.y - start.y) * ratio),
    });
  }
  sampled.push(points[points.length - 1]);
  return sampled;
}

function challengeLabel(status) {
  if (status.entityType === "product") return `Sản phẩm ${status.entityId || ""}`.trim();
  if (status.entityType === "video") return `Video ${status.entityId || ""}`.trim();
  return "Phiên TikTok";
}

export default function CaptchaChallengeModal({ authUser }) {
  const isAdmin = authUser?.role === "admin";
  const [status, setStatus] = useState(IDLE_STATUS);
  const [frameUrl, setFrameUrl] = useState("");
  const [minimized, setMinimized] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const imageRef = useRef(null);
  const dragMarkerRef = useRef(null);
  const dragGuideRef = useRef(null);
  const dragPointsRef = useRef([]);
  const dragStartRef = useRef(null);
  const dragRectRef = useRef(null);
  const dragVisualPointRef = useRef(null);
  const dragVisualFrameRef = useRef(null);
  const dragInteractionRef = useRef(false);
  const frameLoadInFlightRef = useRef(false);
  const pointerIdRef = useRef(null);
  const wasRequiredRef = useRef(false);
  const resumeInFlightRef = useRef(false);

  const applyStatus = useCallback((nextStatus) => {
    if (!nextStatus || typeof nextStatus !== "object") return;
    setStatus(nextStatus);
    if (nextStatus.required && !wasRequiredRef.current) {
      setMinimized(false);
      setMessage("TikTok cần xác minh. Hãy kéo CAPTCHA ngay trong khung bên dưới.");
      setError("");
    }
    wasRequiredRef.current = Boolean(nextStatus.required);
  }, []);

  const loadStatus = useCallback(async () => {
    if (!isAdmin || dragInteractionRef.current) return;
    try {
      const nextStatus = await apiFetch("/media/captcha/status", {
        cacheTtlMs: 0,
        timeoutMs: 6_000,
      });
      if (dragInteractionRef.current) return;
      applyStatus(nextStatus);
    } catch (requestError) {
      if (status.required) {
        setError(requestError.message || "Không đọc được trạng thái CAPTCHA.");
      }
    }
  }, [applyStatus, isAdmin, status.required]);

  const loadFrame = useCallback(async () => {
    if (
      !isAdmin
      || !status.required
      || dragInteractionRef.current
      || frameLoadInFlightRef.current
    ) return;
    frameLoadInFlightRef.current = true;
    let nextUrl = "";
    try {
      const { blob } = await apiBlob(`/media/captcha/frame?t=${Date.now()}`, {
        signal: AbortSignal.timeout(8_000),
      });
      nextUrl = URL.createObjectURL(blob);
      const decodedFrame = new Image();
      decodedFrame.src = nextUrl;
      await decodedFrame.decode().catch(() => {});
      if (dragInteractionRef.current) {
        URL.revokeObjectURL(nextUrl);
        nextUrl = "";
        return;
      }
      const committedUrl = nextUrl;
      setFrameUrl((previousUrl) => {
        if (previousUrl) URL.revokeObjectURL(previousUrl);
        return committedUrl;
      });
      nextUrl = "";
    } catch (requestError) {
      if (!dragInteractionRef.current && requestError?.status !== 409) {
        setError(requestError.message || "Không tải được màn hình CAPTCHA.");
      }
    } finally {
      if (nextUrl) URL.revokeObjectURL(nextUrl);
      frameLoadInFlightRef.current = false;
    }
  }, [isAdmin, status.required]);

  const resumeCrawler = useCallback(async () => {
    if (resumeInFlightRef.current) return;
    resumeInFlightRef.current = true;
    setBusy(true);
    setError("");
    setMessage("Đã xác minh. Đang lưu phiên và tiếp tục hàng đợi cào ảnh...");
    try {
      const result = await apiFetch("/media/captcha/resume", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
        cacheTtlMs: 0,
        timeoutMs: 20_000,
      });
      setStatus(IDLE_STATUS);
      wasRequiredRef.current = false;
      setMessage(result.recoveryScheduled
        ? "Xác minh thành công. Hệ thống đang tiếp tục cào các ảnh còn thiếu."
        : "Xác minh thành công. Phiên TikTok đã sẵn sàng.");
      announceMediaRetry();
      window.setTimeout(() => {
        setMessage("");
        setMinimized(false);
      }, 3500);
    } catch (requestError) {
      const nextCaptcha = requestError?.payload?.captcha;
      if (nextCaptcha) applyStatus(nextCaptcha);
      setError(requestError.message || "Chưa thể tiếp tục hàng đợi.");
    } finally {
      setBusy(false);
      resumeInFlightRef.current = false;
    }
  }, [applyStatus]);

  useEffect(() => {
    if (!isAdmin) return undefined;
    loadStatus();
    const pollInterval = window.setInterval(loadStatus, status.required ? 1200 : 5000);
    return () => window.clearInterval(pollInterval);
  }, [isAdmin, loadStatus, status.required]);

  useEffect(() => {
    if (!isAdmin || !status.required || minimized || dragging || busy) return undefined;
    loadFrame();
    const frameInterval = window.setInterval(loadFrame, 1300);
    return () => window.clearInterval(frameInterval);
  }, [busy, dragging, isAdmin, loadFrame, minimized, status.required]);

  useEffect(() => {
    if (!isAdmin) return undefined;
    const handleCaptchaRequired = () => {
      setMinimized(false);
      loadStatus();
    };
    window.addEventListener(CAPTCHA_REQUIRED_EVENT, handleCaptchaRequired);
    return () => window.removeEventListener(CAPTCHA_REQUIRED_EVENT, handleCaptchaRequired);
  }, [isAdmin, loadStatus]);

  useEffect(() => {
    if (status.solved) resumeCrawler();
  }, [resumeCrawler, status.solved]);

  useEffect(() => () => {
    if (frameUrl) URL.revokeObjectURL(frameUrl);
  }, [frameUrl]);

  const resetDragVisual = useCallback(() => {
    if (dragVisualFrameRef.current !== null) {
      window.cancelAnimationFrame(dragVisualFrameRef.current);
      dragVisualFrameRef.current = null;
    }
    dragMarkerRef.current?.classList.remove("is-visible");
    dragGuideRef.current?.classList.remove("is-visible");
    dragStartRef.current = null;
    dragRectRef.current = null;
    dragVisualPointRef.current = null;
  }, []);

  const scheduleDragVisual = useCallback((point) => {
    dragVisualPointRef.current = point;
    if (dragVisualFrameRef.current !== null) return;
    dragVisualFrameRef.current = window.requestAnimationFrame(() => {
      dragVisualFrameRef.current = null;
      const marker = dragMarkerRef.current;
      const guide = dragGuideRef.current;
      const start = dragStartRef.current;
      const current = dragVisualPointRef.current;
      const rect = dragRectRef.current;
      if (!marker || !guide || !start || !current || !rect) return;

      const startX = start.x * rect.width;
      const startY = start.y * rect.height;
      const currentX = current.x * rect.width;
      const currentY = current.y * rect.height;
      const deltaX = currentX - startX;
      const deltaY = currentY - startY;

      marker.style.transform = `translate3d(${currentX}px, ${currentY}px, 0) translate(-50%, -50%)`;
      guide.style.left = `${startX}px`;
      guide.style.top = `${startY}px`;
      guide.style.width = `${Math.hypot(deltaX, deltaY)}px`;
      guide.style.transform = `translateY(-50%) rotate(${Math.atan2(deltaY, deltaX)}rad)`;
      marker.classList.add("is-visible");
      guide.classList.add("is-visible");
    });
  }, []);

  const pointFromEvent = useCallback((event) => {
    const image = imageRef.current;
    if (!image) return null;
    const rect = image.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    return {
      x: clampUnit((event.clientX - rect.left) / rect.width),
      y: clampUnit((event.clientY - rect.top) / rect.height),
    };
  }, []);

  const handlePointerDown = useCallback((event) => {
    if (busy || !status.required) return;
    if (event.pointerType === "mouse" && event.button !== 0) return;
    const point = pointFromEvent(event);
    if (!point) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    pointerIdRef.current = event.pointerId;
    dragPointsRef.current = [point];
    dragStartRef.current = point;
    dragRectRef.current = event.currentTarget.getBoundingClientRect();
    dragInteractionRef.current = true;
    setDragging(true);
    setError("");
    setMessage("Đang ghi đường kéo — giữ chuột và thả tại vị trí cần khớp.");
    scheduleDragVisual(point);
  }, [busy, pointFromEvent, scheduleDragVisual, status.required]);

  const handlePointerMove = useCallback((event) => {
    if (pointerIdRef.current !== event.pointerId) return;
    event.preventDefault();
    const coalescedEvents = event.nativeEvent?.getCoalescedEvents?.();
    const samples = coalescedEvents?.length ? coalescedEvents : [event];
    let latestPoint = null;
    samples.forEach((sample) => {
      const point = pointFromEvent(sample);
      if (!point) return;
      recordPointerPoint(dragPointsRef.current, point);
      latestPoint = point;
    });
    if (latestPoint) scheduleDragVisual(latestPoint);
  }, [pointFromEvent, scheduleDragVisual]);

  const submitPointerPath = useCallback(async (event) => {
    if (pointerIdRef.current !== event.pointerId) return;
    event.preventDefault();
    const finalPoint = pointFromEvent(event);
    if (finalPoint) recordPointerPoint(dragPointsRef.current, finalPoint, true);
    if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    pointerIdRef.current = null;
    const rawPoints = dragPointsRef.current;
    dragPointsRef.current = [];
    setDragging(false);
    resetDragVisual();
    if (!rawPoints.length) {
      dragInteractionRef.current = false;
      return;
    }

    const first = rawPoints[0];
    const last = rawPoints[rawPoints.length - 1];
    const isClick = rawPoints.length < 3 || Math.hypot(last.x - first.x, last.y - first.y) < 0.008;
    const points = isClick ? rawPoints : resamplePointerPath(rawPoints);
    setBusy(true);
    setError("");
    setMessage(isClick ? "Đang gửi thao tác bấm..." : "Đang chuyển đường kéo vào TikTok...");
    try {
      const nextStatus = await apiFetch(
        isClick ? "/media/captcha/click" : "/media/captcha/drag",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(isClick ? last : { points }),
          cacheTtlMs: 0,
          timeoutMs: 20_000,
        },
      );
      dragInteractionRef.current = false;
      applyStatus(nextStatus);
      if (nextStatus.required) {
        setMessage("TikTok chưa chấp nhận. Bạn có thể kéo lại trên ảnh mới.");
        await loadFrame();
      }
    } catch (requestError) {
      dragInteractionRef.current = false;
      setError(requestError.message || "Không gửi được thao tác CAPTCHA.");
    } finally {
      dragInteractionRef.current = false;
      setBusy(false);
    }
  }, [applyStatus, loadFrame, pointFromEvent, resetDragVisual]);

  const cancelPointerPath = useCallback((event) => {
    if (event && pointerIdRef.current !== event.pointerId) return;
    pointerIdRef.current = null;
    dragPointsRef.current = [];
    dragInteractionRef.current = false;
    setDragging(false);
    resetDragVisual();
    setMessage("Đường kéo đã hủy. Hãy giữ chuột và kéo lại một mạch.");
  }, [resetDragVisual]);

  const handleReload = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const nextStatus = await apiFetch("/media/captcha/reload", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
        cacheTtlMs: 0,
        timeoutMs: 65_000,
      });
      applyStatus(nextStatus);
      await loadFrame();
    } catch (requestError) {
      setError(requestError.message || "Không tải lại được CAPTCHA.");
    } finally {
      setBusy(false);
    }
  }, [applyStatus, loadFrame]);

  if (!isAdmin) return null;

  if (status.required && minimized) {
    return (
      <button
        type="button"
        className="captcha-challenge-pill"
        onClick={() => setMinimized(false)}
      >
        TikTok cần xác minh
      </button>
    );
  }

  if (!status.required && !status.solved && !message) return null;

  return (
    <div className="captcha-challenge-backdrop" role="presentation">
      <section
        className="captcha-challenge-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="captcha-challenge-title"
      >
        <header className="captcha-challenge-header">
          <div>
            <div className="captcha-challenge-kicker">XÁC MINH THỦ CÔNG · CÙNG PHIÊN SCRAPER</div>
            <h2 id="captcha-challenge-title">TikTok cần xác minh</h2>
            <p>{challengeLabel(status)}</p>
          </div>
          {status.required ? (
            <button
              type="button"
              className="captcha-challenge-minimize"
              onClick={() => setMinimized(true)}
              disabled={busy}
            >
              Thu nhỏ
            </button>
          ) : null}
        </header>

        {status.required ? (
          <>
            <div className="captcha-challenge-instructions">
              Giữ chuột và kéo một mạch trực tiếp trên ảnh. Khung sẽ đứng yên trong lúc kéo,
              dấu xanh sẽ bám theo con trỏ; khi thả chuột, đường kéo mới được chuyển vào TikTok.
            </div>
            <div className={`captcha-challenge-frame ${busy ? "is-busy" : ""} ${dragging ? "is-dragging" : ""}`}>
              {frameUrl ? (
                <img
                  ref={imageRef}
                  src={frameUrl}
                  alt="Màn hình xác minh TikTok"
                  draggable="false"
                  onPointerDown={handlePointerDown}
                  onPointerMove={handlePointerMove}
                  onPointerUp={submitPointerPath}
                  onPointerCancel={cancelPointerPath}
                  onContextMenu={(event) => event.preventDefault()}
                  onDragStart={(event) => event.preventDefault()}
                />
              ) : (
                <div className="captcha-challenge-loading">Đang tải màn hình CAPTCHA...</div>
              )}
              <div ref={dragGuideRef} className="captcha-challenge-drag-guide" aria-hidden="true" />
              <div ref={dragMarkerRef} className="captcha-challenge-drag-marker" aria-hidden="true">
                <span />
              </div>
              {busy ? <div className="captcha-challenge-busy">Đang xử lý thao tác...</div> : null}
            </div>
          </>
        ) : null}

        <footer className="captcha-challenge-footer">
          <div className="captcha-challenge-feedback" aria-live="polite">
            {error ? <span className="captcha-challenge-error">{error}</span> : message}
          </div>
          {status.required ? (
            <button
              type="button"
              className="btn captcha-challenge-reload"
              onClick={handleReload}
              disabled={busy}
            >
              Tải lại CAPTCHA
            </button>
          ) : null}
        </footer>
      </section>
    </div>
  );
}
