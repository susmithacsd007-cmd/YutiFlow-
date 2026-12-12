import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "./Language";
import PickerPopover from "./PickerPopover";

function monthValue(year: number, month: number) {
  return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}`;
}

export function currentMonth() {
  const now = new Date();
  return monthValue(now.getFullYear(), now.getMonth() + 1);
}

function shiftMonth(value: string, amount: number) {
  const [year, month] = value.split("-").map(Number);
  const index = (year - 1) * 12 + month - 1 + amount;
  return index < 0 || index >= 9999 * 12 ? undefined : monthValue(Math.floor(index / 12) + 1, index % 12 + 1);
}

function formatMonth(value: string, locale: string, short = false) {
  return new Intl.DateTimeFormat(locale, {
    month: short ? "short" : "long", year: short ? undefined : "numeric", timeZone: "UTC", calendar: "gregory",
  }).format(new Date(`${value}-01T00:00:00Z`));
}

function MonthOptions({value, choose}: {value: string; choose: (value: string) => void}) {
  const {language, t} = useLanguage();
  const locale = `${language}-IN`;
  const [year, setYear] = useState(() => Number(value.slice(0, 4)));
  return <>
    <div className="month-year-bar">
      <button className="period-arrow" type="button" aria-label={t("Previous year")} disabled={year === 1} onClick={() => setYear(year - 1)}>
        <ChevronLeft size={17} aria-hidden="true"/>
      </button>
      <strong aria-live="polite">{new Intl.NumberFormat(locale, {useGrouping: false}).format(year)}</strong>
      <button className="period-arrow" type="button" aria-label={t("Next year")} disabled={year === 9999} onClick={() => setYear(year + 1)}>
        <ChevronRight size={17} aria-hidden="true"/>
      </button>
    </div>
    <div className="month-options">
      {Array.from({length: 12}, (_, index) => monthValue(year, index + 1)).map(month => <button type="button" key={month}
        aria-label={formatMonth(month, locale)} aria-pressed={month === value} data-picker-focus={month === value || undefined}
        onClick={() => choose(month)}>{formatMonth(month, locale, true)}</button>)}
    </div>
  </>;
}

export default function MonthPicker({value, onChange}: {value: string; onChange: (value: string) => void}) {
  const {language, t} = useLanguage();
  const previous = shiftMonth(value, -1);
  const next = shiftMonth(value, 1);
  return <div className="month-picker">
    <button className="period-arrow" type="button" aria-label={t("Previous month")} disabled={!previous} onClick={() => previous && onChange(previous)}>
      <ChevronLeft size={17} aria-hidden="true"/>
    </button>
    <PickerPopover className="month-picker-dropdown" label={t("Completion month")} trigger={<>
      <CalendarDays size={16} aria-hidden="true"/><span className="sr-only">{t("Completion month")} </span>
      <span>{formatMonth(value, `${language}-IN`)}</span><ChevronDown className="picker-chevron" size={14} aria-hidden="true"/>
    </>}>
      {close => <MonthOptions value={value} choose={month => {onChange(month); close();}}/>}
    </PickerPopover>
    <button className="period-arrow" type="button" aria-label={t("Next month")} disabled={!next} onClick={() => next && onChange(next)}>
      <ChevronRight size={17} aria-hidden="true"/>
    </button>
  </div>;
}
