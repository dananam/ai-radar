/**
 * HKT weekday & Hong Kong public holiday guard for Cloudflare Worker cron triggers.
 *
 * Uses the official Hong Kong Government 1823 public holiday JSON feed
 * (https://www.1823.gov.hk/common/ical/en.json) with a verified 2026-2027
 * GovHK gazetted general holiday fallback if 1823 is temporarily unreachable.
 */

export const HK_HOLIDAYS_1823_URL = "https://www.1823.gov.hk/common/ical/en.json";

// Official GovHK gazetted General Holidays (fallback if 1823 API is unreachable)
export const FALLBACK_HK_HOLIDAYS = Object.freeze({
  // 2026 (https://www.gov.hk/en/about/abouthk/holiday/2026.htm)
  "2026-01-01": "The first day of January",
  "2026-02-17": "Lunar New Year's Day",
  "2026-02-18": "The second day of Lunar New Year",
  "2026-02-19": "The third day of Lunar New Year",
  "2026-04-03": "Good Friday",
  "2026-04-04": "The day following Good Friday",
  "2026-04-06": "The day following Ching Ming Festival",
  "2026-04-07": "The day following Easter Monday",
  "2026-05-01": "Labour Day",
  "2026-05-25": "The day following the Birthday of the Buddha",
  "2026-06-19": "Tuen Ng Festival",
  "2026-07-01": "Hong Kong Special Administrative Region Establishment Day",
  "2026-09-26": "The day following the Chinese Mid-Autumn Festival",
  "2026-10-01": "National Day",
  "2026-10-19": "The day following Chung Yeung Festival",
  "2026-12-25": "Christmas Day",
  "2026-12-26": "The first weekday after Christmas Day",
  // 2027 (https://www.gov.hk/en/about/abouthk/holiday/2027.htm)
  "2027-01-01": "The first day of January",
  "2027-02-06": "Lunar New Year's Day",
  "2027-02-08": "The third day of Lunar New Year",
  "2027-02-09": "The fourth day of Lunar New Year",
  "2027-03-26": "Good Friday",
  "2027-03-27": "The day following Good Friday",
  "2027-03-29": "Easter Monday",
  "2027-04-05": "Ching Ming Festival",
  "2027-05-01": "Labour Day",
  "2027-05-13": "The Birthday of the Buddha",
  "2027-06-09": "Tuen Ng Festival",
  "2027-07-01": "Hong Kong Special Administrative Region Establishment Day",
  "2027-09-16": "The day following the Chinese Mid-Autumn Festival",
  "2027-10-01": "National Day",
  "2027-10-08": "Chung Yeung Festival",
  "2027-12-25": "Christmas Day",
  "2027-12-27": "The first weekday after Christmas Day",
});

const WEEKEND_SHORT_NAMES = new Set(["Sat", "Sun"]);

export function getHktDateInfo(date = new Date()) {
  const d = date instanceof Date ? date : new Date(date);
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Hong_Kong",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    weekday: "short",
  }).formatToParts(d);

  const map = {};
  for (const part of parts) {
    if (part.type !== "literal") map[part.type] = part.value;
  }

  const year = Number(map.year);
  const hktDate = `${map.year}-${map.month}-${map.day}`;
  const weekday = map.weekday;
  return {
    hktDate,
    year,
    weekday,
    isWeekend: WEEKEND_SHORT_NAMES.has(weekday),
  };
}

function parseYyyymmddToUtcDate(value) {
  const digits = String(value || "").replace(/\D/g, "");
  if (digits.length < 8) return null;
  const year = Number(digits.slice(0, 4));
  const month = Number(digits.slice(4, 6));
  const day = Number(digits.slice(6, 8));
  const utc = new Date(Date.UTC(year, month - 1, day));
  if (
    utc.getUTCFullYear() !== year ||
    utc.getUTCMonth() !== month - 1 ||
    utc.getUTCDate() !== day
  ) {
    return null;
  }
  return utc;
}

function formatUtcIsoDate(utcDate) {
  const y = String(utcDate.getUTCFullYear()).padStart(4, "0");
  const m = String(utcDate.getUTCMonth() + 1).padStart(2, "0");
  const d = String(utcDate.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function parse1823Holidays(rawText) {
  const cleaned = String(rawText || "").replace(/^\uFEFF/, "").trim();
  const payload = JSON.parse(cleaned);
  const calendars = payload?.vcalendar;
  if (!Array.isArray(calendars) || calendars.length === 0) {
    throw new Error("Invalid 1823 JSON: missing vcalendar list");
  }

  const holidays = {};
  const years = new Set();

  for (const cal of calendars) {
    const events = cal?.vevent;
    if (!Array.isArray(events)) continue;
    for (const ev of events) {
      if (!ev || typeof ev !== "object") continue;
      const startVal = Array.isArray(ev.dtstart) ? ev.dtstart[0] : ev.dtstart;
      const startDate = parseYyyymmddToUtcDate(startVal);
      if (!startDate) continue;

      const summary = String(ev.summary || "Hong Kong Public Holiday").trim();
      const endVal = Array.isArray(ev.dtend) ? ev.dtend[0] : ev.dtend;
      const endDate = parseYyyymmddToUtcDate(endVal);

      if (endDate && endDate.getTime() > startDate.getTime()) {
        const cur = new Date(startDate.getTime());
        while (cur.getTime() < endDate.getTime()) {
          holidays[formatUtcIsoDate(cur)] = summary;
          years.add(cur.getUTCFullYear());
          cur.setUTCDate(cur.getUTCDate() + 1);
        }
      } else {
        holidays[formatUtcIsoDate(startDate)] = summary;
        years.add(startDate.getUTCFullYear());
      }
    }
  }

  if (Object.keys(holidays).length === 0) {
    throw new Error("Invalid 1823 JSON: no vevent holiday dates found");
  }
  return { holidays, years };
}

export async function loadHkPublicHolidays(targetYear, fetchFn = fetch) {
  try {
    const resp = await fetchFn(HK_HOLIDAYS_1823_URL, {
      headers: { "User-Agent": "AIRadarWorker/1.0 (+https://github.com/dananam/ai-radar)" },
      signal: typeof AbortSignal !== "undefined" && AbortSignal.timeout ? AbortSignal.timeout(8000) : undefined,
      cf: { cacheTtl: 43200 },
    });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const rawText = await resp.text();
    const { holidays, years } = parse1823Holidays(rawText);
    if (years.has(targetYear)) {
      return { holidays, source: "1823_live" };
    }
    return {
      holidays: { ...FALLBACK_HK_HOLIDAYS, ...holidays },
      source: "1823_live_plus_fallback",
    };
  } catch (err) {
    console.warn(
      JSON.stringify({
        event: "hk_holiday_fetch_fallback",
        error: err instanceof Error ? err.message : String(err),
      })
    );
    return { holidays: { ...FALLBACK_HK_HOLIDAYS }, source: "govhk_fallback" };
  }
}

export async function evaluateHktScheduleGuard(date = new Date(), fetchFn = fetch) {
  const { hktDate, year, weekday, isWeekend } = getHktDateInfo(date);
  if (isWeekend) {
    return {
      shouldRun: false,
      reason: "weekend",
      hktDate,
      weekday,
      holidayName: "",
      holidaySource: "calendar_weekday",
    };
  }

  const { holidays, source } = await loadHkPublicHolidays(year, fetchFn);
  const holidayName = holidays[hktDate] || "";
  if (holidayName) {
    return {
      shouldRun: false,
      reason: "hk_public_holiday",
      hktDate,
      weekday,
      holidayName,
      holidaySource: source,
    };
  }

  return {
    shouldRun: true,
    reason: "working_day",
    hktDate,
    weekday,
    holidayName: "",
    holidaySource: source,
  };
}
