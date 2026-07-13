import React, { useState, useRef, useEffect } from "react";
import { createPortal } from "react-dom";

export default function SearchableSelect({ value, onChange, options, placeholder = "Select...", style = {} }) {
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const [rect, setRect] = useState(null);
  const ref = useRef(null);    // wrapper (input)
  const ddRef = useRef(null);  // dropdown panel (portal)
  const inputRef = useRef(null);

  // Close on outside click — bỏ qua click trong input lẫn trong panel (panel ở portal nên check riêng).
  useEffect(() => {
    const handler = (e) => {
      if (ref.current?.contains(e.target)) return;
      if (ddRef.current?.contains(e.target)) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  // Khi mở: bám vị trí input (cập nhật khi scroll/resize) để panel fixed đặt đúng chỗ.
  useEffect(() => {
    if (!open) return;
    const update = () => { if (ref.current) setRect(ref.current.getBoundingClientRect()); };
    update();
    window.addEventListener("scroll", update, true);
    window.addEventListener("resize", update);
    return () => {
      window.removeEventListener("scroll", update, true);
      window.removeEventListener("resize", update);
    };
  }, [open]);

  const displayValue = value
    ? options.find((o) => o.value === value)?.label || value
    : "";

  const filtered = options.filter((o) =>
    o.label.toLowerCase().includes(search.toLowerCase())
  );
  const isMobile = typeof window !== "undefined" && window.innerWidth <= 768;
  const panelWidth = isMobile
    ? Math.min(window.innerWidth - 16, Math.max(rect?.width || 0, 280))
    : rect?.width;
  const panelLeft = isMobile
    ? Math.max(8, Math.min(rect?.left || 8, window.innerWidth - panelWidth - 8))
    : rect?.left;

  const toggleDropdown = () => {
    setOpen((current) => {
      if (current) {
        inputRef.current?.blur();
        return false;
      }
      setSearch("");
      window.requestAnimationFrame(() => inputRef.current?.focus());
      return true;
    });
  };

  const handleKeyDown = (event) => {
    if (event.key === "Escape") {
      setSearch("");
      setOpen(false);
      inputRef.current?.blur();
      return;
    }

    if (event.key !== "Enter" || !open) return;

    event.preventDefault();
    const normalizedSearch = search.trim().toLowerCase();
    const selectedOption = filtered.find((option) => (
      option.label.toLowerCase() === normalizedSearch ||
      String(option.value).toLowerCase() === normalizedSearch
    )) || filtered[0];

    if (!selectedOption) return;
    onChange(selectedOption.value);
    setSearch("");
    setOpen(false);
  };

  return (
    <div ref={ref} className="searchable-select" style={style}>
      <input
        ref={inputRef}
        type="text"
        className="input searchable-input"
        value={open ? search : displayValue}
        placeholder={placeholder}
        onChange={(e) => {
          setSearch(e.target.value);
          if (!open) setOpen(true);
        }}
        onFocus={() => {
          setOpen(true);
          setSearch("");
        }}
        onKeyDown={handleKeyDown}
        style={{ width: "100%" }}
      />
      <button
        type="button"
        className="searchable-caret-button"
        onMouseDown={(event) => event.preventDefault()}
        onClick={toggleDropdown}
        aria-label={open ? "Close options" : "Open options"}
        aria-expanded={open}
      >
        <span className={`searchable-caret ${open ? "open" : ""}`} aria-hidden="true" />
      </button>
      {open && rect && createPortal(
        <div
          ref={ddRef}
          className="searchable-dropdown"
          style={{
            position: "fixed",
            top: rect.bottom + 2,
            left: panelLeft,
            width: panelWidth,
            right: "auto",
            zIndex: 99999,
          }}
        >
          {filtered.length === 0 ? (
            <div className="dropdown-item dropdown-empty">No results</div>
          ) : (
            filtered.map((o) => (
              <div
                key={o.value}
                className={`dropdown-item ${value === o.value ? "active" : ""}`}
                onMouseDown={() => {
                  onChange(o.value);
                  setSearch("");
                  setOpen(false);
                }}
              >
                {o.label}
                {o.sub && <span className="dropdown-sub">{o.sub}</span>}
              </div>
            ))
          )}
        </div>,
        document.body
      )}
    </div>
  );
}
