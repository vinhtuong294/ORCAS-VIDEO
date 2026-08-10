export const CUSTOM_PERIOD = "CUSTOM";
export const CURRENT_US_WEEK_PERIOD = "CURRENT_US_WEEK";
export const TODAY_US_PERIOD = "TODAY_US";
export const REPORTING_TIME_ZONE = "GMT-07:00";
export const REPORTING_UTC_OFFSET_MINUTES = -7 * 60;
export const SUBMITTABLE_DATA_LAG_DAYS = 1;

const VIETNAM_UTC_OFFSET_MINUTES = 7 * 60;
const DASHBOARD_CUTOFF_HOUR_VN = 10;

function parseDateKey(dateKey) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateKey || "")) return null;

  const [year, month, day] = dateKey.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day
  ) {
    return null;
  }

  return date;
}

function formatDateKey(date) {
  return [
    date.getUTCFullYear(),
    String(date.getUTCMonth() + 1).padStart(2, "0"),
    String(date.getUTCDate()).padStart(2, "0"),
  ].join("-");
}

function addDays(date, days) {
  const next = new Date(date.getTime());
  next.setUTCDate(next.getUTCDate() + days);
  return next;
}

function normalizeDates(dates = []) {
  if (!Array.isArray(dates)) return [];
  return [...new Set(dates.filter((date) => parseDateKey(date)))].sort();
}

function maxDateKey(...dateKeys) {
  return dateKeys.filter(Boolean).sort().at(-1) || "";
}

function getDateKeyInFixedOffset(date, offsetMinutes) {
  const shifted = new Date(date.getTime() + offsetMinutes * 60_000);
  return formatDateKey(shifted);
}

export function getLatestSubmittableDate(now = new Date()) {
  const reportingToday = parseDateKey(getReportingTodayDate(now));
  return formatDateKey(addDays(reportingToday, -SUBMITTABLE_DATA_LAG_DAYS));
}

export function getReportingTodayDate(now = new Date()) {
  return getDateKeyInFixedOffset(now, REPORTING_UTC_OFFSET_MINUTES);
}

function getReportingDateTime(value) {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return null;

  return new Date(
    date.getTime() + REPORTING_UTC_OFFSET_MINUTES * 60_000
  );
}

export function formatReportingDateTime(value, locale = "en-US", options = {}) {
  const reportingDate = getReportingDateTime(value);
  if (!reportingDate) return "";

  return reportingDate.toLocaleString(locale, { timeZone: "UTC", ...options });
}

export function formatReportingTime(value, locale = "en-US") {
  const reportingDate = getReportingDateTime(value);
  if (!reportingDate) return "";

  return reportingDate.toLocaleTimeString(locale, {
    timeZone: "UTC",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function getDashboardYesterdayDate(now = new Date()) {
  const vietnamNow = new Date(now.getTime() + VIETNAM_UTC_OFFSET_MINUTES * 60_000);
  const lagDays = vietnamNow.getUTCHours() >= DASHBOARD_CUTOFF_HOUR_VN ? 2 : 3;
  return formatDateKey(addDays(vietnamNow, -lagDays));
}

export function getCurrentUSWeekRange(now = new Date()) {
  const today = parseDateKey(getReportingTodayDate(now));
  const day = today.getUTCDay();
  const daysFromMonday = (day + 6) % 7;
  const weekStart = addDays(today, -daysFromMonday);
  const weekEnd = addDays(weekStart, 6);

  return {
    startDate: formatDateKey(weekStart),
    endDate: formatDateKey(weekEnd),
  };
}

export function getCalendarDateRange(startDate, endDate) {
  const start = parseDateKey(startDate);
  const end = parseDateKey(endDate);
  if (!start || !end) return [];

  const minDate = start <= end ? start : end;
  const maxDate = start <= end ? end : start;
  const dates = [];

  for (let cursor = minDate; cursor <= maxDate; cursor = addDays(cursor, 1)) {
    dates.push(formatDateKey(cursor));
  }

  return dates;
}

export function filterDatesByPeriod(dates = [], period = "ALL", customStartDate = "", customEndDate = "") {
  if (period === TODAY_US_PERIOD) {
    return [getLatestSubmittableDate()];
  }

  const normalizedDates = normalizeDates(dates);
  if (normalizedDates.length === 0) return [];

  if (period === CURRENT_US_WEEK_PERIOD) {
    const { startDate, endDate } = getCurrentUSWeekRange();
    return getCalendarDateRange(startDate, endDate);
  }

  const latestSubmittableDate = getLatestSubmittableDate();

  if (period === CUSTOM_PERIOD) {
    const start = customStartDate || normalizedDates[0];
    const end = customEndDate || maxDateKey(normalizedDates.at(-1), latestSubmittableDate);

    return getCalendarDateRange(start, end);
  }

  if (period === "ALL") {
    return getCalendarDateRange(
      normalizedDates[0],
      maxDateKey(normalizedDates.at(-1), latestSubmittableDate)
    );
  }

  if (/^\d{4}-\d{2}$/.test(period)) {
    const monthStart = `${period}-01`;
    const [year, month] = period.split("-").map(Number);
    const monthEnd = formatDateKey(new Date(Date.UTC(year, month, 0)));
    const endDate = period === latestSubmittableDate.slice(0, 7)
      ? latestSubmittableDate
      : monthEnd;

    return getCalendarDateRange(monthStart, endDate);
  }

  const days = Number(period);
  if (Number.isFinite(days) && days > 0) {
    const endDate = parseDateKey(latestSubmittableDate);
    return getCalendarDateRange(formatDateKey(addDays(endDate, 1 - days)), latestSubmittableDate);
  }

  return normalizedDates;
}

export function getPeriodDateRange(dates = [], period = "ALL", customStartDate = "", customEndDate = "") {
  if (period === TODAY_US_PERIOD) {
    const today = getLatestSubmittableDate();
    return { startDate: today, endDate: today };
  }

  if (!Array.isArray(dates) || dates.length === 0) {
    return { startDate: "", endDate: "" };
  }

  if (period === CUSTOM_PERIOD) {
    if (customStartDate && customEndDate && customStartDate > customEndDate) {
      return { startDate: customEndDate, endDate: customStartDate };
    }

    return { startDate: customStartDate, endDate: customEndDate };
  }

  const selectedDates = filterDatesByPeriod(dates, period, customStartDate, customEndDate);
  return {
    startDate: selectedDates[0] || "",
    endDate: selectedDates[selectedDates.length - 1] || "",
  };
}

export function formatDisplayDate(dateKey) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateKey || "")) return dateKey || "";

  const [year, month, day] = dateKey.split("-");
  return `${day}/${month}/${year}`;
}

export function formatDisplayDateRange(startDate, endDate) {
  if (!startDate || !endDate) return "";
  return `${formatDisplayDate(startDate)} - ${formatDisplayDate(endDate)}`;
}
