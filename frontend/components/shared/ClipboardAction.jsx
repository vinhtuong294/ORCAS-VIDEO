import React, { useCallback, useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";

async function writeClipboard(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }

  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();

  try {
    if (!document.execCommand("copy")) {
      throw new Error("Clipboard copy was rejected");
    }
  } finally {
    textarea.remove();
  }
}

export default function ClipboardAction({
  text,
  label,
  successLabel = "Copied",
  unavailableLabel = "Unavailable",
}) {
  const [status, setStatus] = useState("idle");
  const disabled = !String(text || "").trim();
  const displayLabel = disabled
    ? unavailableLabel
    : status === "copied"
      ? successLabel
      : status === "error"
        ? "Copy failed"
        : label;

  useEffect(() => {
    if (status === "idle") return undefined;
    const timerId = window.setTimeout(() => setStatus("idle"), 1500);
    return () => window.clearTimeout(timerId);
  }, [status]);

  const handleCopy = useCallback(async () => {
    if (disabled) return;
    try {
      await writeClipboard(String(text));
      setStatus("copied");
    } catch {
      setStatus("error");
    }
  }, [disabled, text]);

  return (
    <button
      type="button"
      className={`clipboard-action clipboard-action--${status}`}
      onClick={handleCopy}
      disabled={disabled}
      aria-label={displayLabel}
      title={displayLabel}
    >
      {status === "copied" ? <Check size={13} /> : <Copy size={13} />}
      <span aria-live="polite">{displayLabel}</span>
    </button>
  );
}
