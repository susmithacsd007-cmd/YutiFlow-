export const shgTimeZone = "Asia/Kolkata";
const calendar = new Intl.DateTimeFormat("en-CA", { timeZone: shgTimeZone, year: "numeric", month: "2-digit", day: "2-digit" });
const display = new Intl.DateTimeFormat("en-IN", { timeZone: shgTimeZone, day: "numeric", month: "short", year: "numeric" });
const clock = new Intl.DateTimeFormat("en-IN", { timeZone: shgTimeZone, hour: "numeric", minute: "2-digit", hour12: true });
const isoDay = /^\d{4}-\d{2}-\d{2}$/;

export function calendarDay(value: string | Date) {
  if (typeof value === "string" && isoDay.test(value)) return value;
  const instant = new Date(value);
  if (!Number.isFinite(instant.getTime())) return undefined;
  const parts = calendar.formatToParts(instant);
  return ["year", "month", "day"].map(key => parts.find(part => part.type === key)?.value).join("-");
}

export function daysUntil(value: string, now = new Date()) {
  const due = calendarDay(value);
  return due ? Math.round((Date.parse(due) - Date.parse(calendarDay(now) ?? "")) / 86_400_000) : NaN;
}

export function dateLabel(value: string, locale = "en-IN") {
  const instant = new Date(value);
  if (!Number.isFinite(instant.getTime())) return "Date unavailable";
  const formatter = locale === "en-IN" ? display : new Intl.DateTimeFormat(locale, {
    timeZone: shgTimeZone, day: "numeric", month: "short", year: "numeric",
  });
  return formatter.format(instant);
}

export function dateTimeLabel(value: string) {
  const instant = new Date(value);
  return Number.isFinite(instant.getTime()) ? `${display.format(instant)}, ${clock.format(instant).toLowerCase()}` : "Date unavailable";
}

export function deadlineLabel(value: string) {
  const days = daysUntil(value);
  if (!Number.isFinite(days)) return "Date unavailable";
  if (days === 0) return "Due today";
  if (days === 1) return "Due tomorrow";
  return days < 0 ? `${-days} ${days === -1 ? "day" : "days"} overdue` : `${days} days remaining`;
}

const inputClock = new Intl.DateTimeFormat("en-GB", { timeZone: shgTimeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

export function toShgDateTimeInput(value: string) {
  const day = calendarDay(value);
  const date = new Date(value);
  return day && Number.isFinite(date.getTime()) ? `${day}T${inputClock.format(date)}` : "";
}

export function shgDateTimeToIso(value: string) {
  return new Date(`${value}+05:30`).toISOString();
}
