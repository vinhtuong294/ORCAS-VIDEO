import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

export default function MultiSelectDropdown({
  label = "Filter Sellers",
  options = [],
  value = [],
  onChange,
  placeholder = "All sellers",
  searchPlaceholder = "Search sellers...",
  minWidth = 180,
  style = {},
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [rect, setRect] = useState(null);
  const ref = useRef(null);
  const panelRef = useRef(null);

  useEffect(() => {
    const handler = (event) => {
      if (ref.current?.contains(event.target)) return;
      if (panelRef.current?.contains(event.target)) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  useEffect(() => {
    if (!open) return;
    const update = () => {
      if (ref.current) setRect(ref.current.getBoundingClientRect());
    };
    update();
    window.addEventListener("scroll", update, true);
    window.addEventListener("resize", update);
    return () => {
      window.removeEventListener("scroll", update, true);
      window.removeEventListener("resize", update);
    };
  }, [open]);

  const normalizedOptions = useMemo(() => options || [], [options]);
  const filtered = normalizedOptions.filter((option) =>
    option.toLowerCase().includes(search.toLowerCase())
  );

  const toggleItem = (item) => {
    if (value.includes(item)) {
      onChange(value.filter((current) => current !== item));
    } else {
      onChange([...value, item]);
    }
  };

  const toggleAll = () => {
    if (value.length === normalizedOptions.length) {
      onChange([]);
    } else {
      onChange([...normalizedOptions]);
    }
  };

  const activeCount = value.length;
  const isMobile = typeof window !== "undefined" && window.innerWidth <= 768;
  const panelWidth = isMobile
    ? Math.min(window.innerWidth - 16, Math.max(rect?.width || 0, 280))
    : Math.max(rect?.width || 0, 240);
  const panelLeft = isMobile
    ? Math.max(8, Math.min(rect?.left || 8, window.innerWidth - panelWidth - 8))
    : Math.max(8, Math.min(rect?.left || 8, window.innerWidth - panelWidth - 8));
  const displayLabel = activeCount === 0
    ? placeholder
    : activeCount === 1
      ? value[0]
      : `${activeCount} sellers selected`;

  return (
    <div ref={ref} className="ms-dropdown" style={{ minWidth, ...style }}>
      {label && <label className="label">{label}</label>}
      <button
        type="button"
        className={`ms-btn ${open || activeCount > 0 ? "active" : ""}`}
        onClick={() => setOpen((current) => !current)}
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        <span className={`ms-btn-text ${activeCount === 0 ? "placeholder" : ""}`}>
          {displayLabel}
        </span>
        <span className="ms-btn-side">
          {activeCount > 0 && <span className="ms-selected-count">{activeCount}</span>}
          <span className={`ms-caret ${open ? "open" : ""}`} aria-hidden="true" />
        </span>
      </button>

      {open && rect && createPortal(
        <div
          ref={panelRef}
          className="ms-panel"
          style={{
            position: "fixed",
            top: rect.bottom + 2,
            left: panelLeft,
            right: "auto",
            width: panelWidth,
            minWidth: panelWidth,
            maxWidth: window.innerWidth - 16,
            zIndex: 99999,
          }}
        >
          <input
            className="ms-search"
            placeholder={searchPlaceholder}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            autoFocus
          />
          <div className="ms-item ms-item-select-all" onClick={toggleAll}>
            <input
              type="checkbox"
              checked={normalizedOptions.length > 0 && value.length === normalizedOptions.length}
              onChange={toggleAll}
              onClick={(event) => event.stopPropagation()}
            />
            <span>Select all</span>
            <span className="ms-count">{normalizedOptions.length}</span>
          </div>
          <div className="ms-list">
            {filtered.map((option) => (
              <div key={option} className="ms-item" onClick={() => toggleItem(option)}>
                <input
                  type="checkbox"
                  checked={value.includes(option)}
                  onChange={() => toggleItem(option)}
                  onClick={(event) => event.stopPropagation()}
                />
                <span>{option}</span>
              </div>
            ))}
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}
