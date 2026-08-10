import React from "react";
import { createPortal } from "react-dom";
import { DayPicker } from "@daypicker/react";
import { CalendarDays, ChevronDown, X } from "lucide-react";
import {
  CUSTOM_PERIOD,
  CURRENT_US_WEEK_PERIOD,
  TODAY_US_PERIOD,
  formatDisplayDate,
  formatDisplayDateRange,
  getLatestSubmittableDate,
  getPeriodDateRange,
  getReportingTodayDate,
} from "../../utils/datePeriods";

const MONTH_VALUE_PATTERN = /^\d{4}-\d{2}$/;

function dateKeyToDate(dateKey) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateKey || "")) return undefined;
  const [year, month, day] = dateKey.split("-").map(Number);
  return new Date(year, month - 1, day);
}

function dateToDateKey(date) {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) return "";
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
}

function shiftMonth(monthKey, offset) {
  const [year, month] = monthKey.split("-").map(Number);
  const shifted = new Date(Date.UTC(year, month - 1 + offset, 1));
  return `${shifted.getUTCFullYear()}-${String(shifted.getUTCMonth() + 1).padStart(2, "0")}`;
}

function formatMonthLabel(monthKey) {
  const monthDate = dateKeyToDate(`${monthKey}-01`);
  return monthDate?.toLocaleDateString("en-US", { month: "long", year: "numeric" }) || monthKey;
}

function useCompactCalendar() {
  const [isCompact, setIsCompact] = React.useState(
    () => typeof window !== "undefined" && window.matchMedia("(max-width: 980px)").matches
  );

  React.useEffect(() => {
    const media = window.matchMedia("(max-width: 980px)");
    const handleChange = (event) => setIsCompact(event.matches);
    setIsCompact(media.matches);
    media.addEventListener("change", handleChange);
    return () => media.removeEventListener("change", handleChange);
  }, []);

  return isCompact;
}

export default function PeriodFilter({
  label = "Period (US, GMT-7)",
  value,
  onChange,
  dates = [],
  customStartDate = "",
  customEndDate = "",
  onCustomStartDateChange,
  onCustomEndDateChange,
  includeTodayUS = false,
  includeCurrentUSWeek = false,
  allTimeLabel = "All time",
  minWidth = 180,
  todayDateOverride = "",
  style = {},
}) {
  const [isOpen, setIsOpen] = React.useState(false);
  const [popoverStyle, setPopoverStyle] = React.useState({});
  const triggerRef = React.useRef(null);
  const popoverRef = React.useRef(null);
  const isCompact = useCompactCalendar();
  const reportingMonth = getReportingTodayDate().slice(0, 7);
  const previousReportingMonth = shiftMonth(reportingMonth, -1);

  const presets = React.useMemo(() => {
    const options = [{ value: CUSTOM_PERIOD, label: "Custom" }];
    if (includeTodayUS) options.push({ value: TODAY_US_PERIOD, label: "Today" });
    if (includeCurrentUSWeek) options.push({ value: CURRENT_US_WEEK_PERIOD, label: "This week" });
    options.push(
      { value: "7", label: "Last 7 days" },
      { value: "14", label: "Last 14 days" },
      { value: "30", label: "Last 30 days" },
      { value: reportingMonth, label: "This month" },
      { value: previousReportingMonth, label: "Last month" },
      { value: "ALL", label: allTimeLabel }
    );
    return options;
  }, [
    allTimeLabel,
    includeCurrentUSWeek,
    includeTodayUS,
    previousReportingMonth,
    reportingMonth,
  ]);

  const isSupportedValue = presets.some((preset) => preset.value === value) || MONTH_VALUE_PATTERN.test(value || "");
  const selectedValue = isSupportedValue ? value : "7";

  React.useEffect(() => {
    if (value && !isSupportedValue) onChange?.("7");
  }, [isSupportedValue, onChange, value]);

  const resolvePeriodRange = React.useCallback((periodValue) => {
    if (periodValue === TODAY_US_PERIOD && dateKeyToDate(todayDateOverride)) {
      return {
        startDate: todayDateOverride,
        endDate: todayDateOverride,
      };
    }
    return getPeriodDateRange(dates, periodValue, customStartDate, customEndDate);
  }, [customEndDate, customStartDate, dates, todayDateOverride]);

  const activeRange = React.useMemo(
    () => resolvePeriodRange(selectedValue),
    [resolvePeriodRange, selectedValue]
  );
  const activePreset = presets.find((preset) => preset.value === selectedValue);
  const activeLabel = activePreset?.label || (MONTH_VALUE_PATTERN.test(selectedValue)
    ? formatMonthLabel(selectedValue)
    : "Last 7 days");
  const rangeText = activeRange.startDate && activeRange.endDate
    ? formatDisplayDateRange(activeRange.startDate, activeRange.endDate)
    : activeRange.startDate
      ? `${formatDisplayDate(activeRange.startDate)} - Select end date`
      : "";
  const selectedRange = activeRange.startDate
    ? {
        from: dateKeyToDate(activeRange.startDate),
        to: activeRange.endDate ? dateKeyToDate(activeRange.endDate) : undefined,
      }
    : undefined;
  const initialMonth = selectedRange?.from || dateKeyToDate(getLatestSubmittableDate()) || new Date();
  const [visibleMonth, setVisibleMonth] = React.useState(initialMonth);

  const updatePopoverPosition = React.useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger || typeof window === "undefined") return;

    const rect = trigger.getBoundingClientRect();
    const viewportPadding = 12;
    if (window.innerWidth <= 720) {
      setPopoverStyle({
        left: viewportPadding,
        top: viewportPadding,
        width: window.innerWidth - viewportPadding * 2,
        maxHeight: window.innerHeight - viewportPadding * 2,
      });
      return;
    }

    const width = Math.min(820, window.innerWidth - viewportPadding * 2);
    const measuredHeight = popoverRef.current?.offsetHeight || 470;
    const height = Math.min(measuredHeight, window.innerHeight - viewportPadding * 2);
    const left = Math.max(
      viewportPadding,
      Math.min(rect.left, window.innerWidth - width - viewportPadding)
    );
    const spaceBelow = window.innerHeight - rect.bottom - viewportPadding;
    const top = spaceBelow >= height
      ? rect.bottom + 8
      : Math.max(viewportPadding, rect.top - height - 8);

    setPopoverStyle({ left, top, width, maxHeight: window.innerHeight - top - viewportPadding });
  }, []);

  React.useLayoutEffect(() => {
    if (!isOpen) return undefined;
    updatePopoverPosition();
    const frame = window.requestAnimationFrame(updatePopoverPosition);
    window.addEventListener("resize", updatePopoverPosition);
    window.addEventListener("scroll", updatePopoverPosition, { passive: true });
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("resize", updatePopoverPosition);
      window.removeEventListener("scroll", updatePopoverPosition);
    };
  }, [isOpen, updatePopoverPosition]);

  React.useEffect(() => {
    if (!isOpen) return undefined;

    const handlePointerDown = (event) => {
      if (triggerRef.current?.contains(event.target) || popoverRef.current?.contains(event.target)) return;
      setIsOpen(false);
    };
    const handleKeyDown = (event) => {
      if (event.key !== "Escape") return;
      setIsOpen(false);
      triggerRef.current?.focus();
    };

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen]);

  const togglePicker = () => {
    if (!isOpen) setVisibleMonth(selectedRange?.from || initialMonth);
    setIsOpen((open) => !open);
  };

  const selectPreset = (presetValue) => {
    if (presetValue === CUSTOM_PERIOD && !customStartDate && activeRange.startDate) {
      onCustomStartDateChange?.(activeRange.startDate);
      onCustomEndDateChange?.(activeRange.endDate);
    }

    const nextRange = resolvePeriodRange(presetValue);
    setVisibleMonth(dateKeyToDate(nextRange.startDate) || initialMonth);
    onChange?.(presetValue);
  };

  const selectCalendarRange = (range) => {
    if (!range?.from) return;
    const startDate = dateToDateKey(range.from);
    const endDate = range.to ? dateToDateKey(range.to) : "";
    onChange?.(CUSTOM_PERIOD);
    onCustomStartDateChange?.(startDate);
    onCustomEndDateChange?.(endDate);
  };

  const popup = isOpen && typeof document !== "undefined" && createPortal(
    <div
      ref={popoverRef}
      className="period-picker-popover"
      style={popoverStyle}
      role="dialog"
      aria-label={`${label} picker`}
    >
      <aside className="period-picker-sidebar">
        <div className="period-picker-sidebar-title">Quick ranges</div>
        <div className="period-picker-presets">
          {presets.map((preset) => (
            <button
              key={preset.value}
              type="button"
              className={`period-picker-preset${selectedValue === preset.value ? " active" : ""}`}
              onClick={() => selectPreset(preset.value)}
            >
              {preset.label}
            </button>
          ))}
        </div>
      </aside>

      <section className="period-picker-calendar-panel">
        <div className="period-picker-popup-header">
          <div className="period-picker-popup-summary">
            <span>{activeLabel}</span>
            <strong>{rangeText || "Select a date range"}</strong>
          </div>
          <button
            type="button"
            className="period-picker-close"
            onClick={() => setIsOpen(false)}
            aria-label="Close date range picker"
            title="Close"
          >
            <X size={18} strokeWidth={2} />
          </button>
        </div>
        <div className="period-picker-calendar">
          <DayPicker
            mode="range"
            selected={selectedRange}
            onSelect={selectCalendarRange}
            month={visibleMonth}
            onMonthChange={setVisibleMonth}
            numberOfMonths={isCompact ? 1 : 2}
            pagedNavigation
            fixedWeeks
            showOutsideDays
            weekStartsOn={1}
            resetOnSelect
          />
        </div>
      </section>
    </div>,
    document.body
  );

  return (
    <div className="period-filter period-picker" style={{ minWidth, ...style }}>
      <label className="label">{label}</label>
      <button
        ref={triggerRef}
        type="button"
        className={`period-picker-trigger${isOpen ? " open" : ""}`}
        onClick={togglePicker}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
      >
        <span className="period-picker-trigger-copy">
          <span className="period-picker-trigger-label">{activeLabel}</span>
        </span>
        <span className="period-picker-trigger-icons" aria-hidden="true">
          <CalendarDays size={18} strokeWidth={2} />
          <ChevronDown className="period-picker-chevron" size={16} strokeWidth={2.2} />
        </span>
      </button>
      {popup}
    </div>
  );
}
