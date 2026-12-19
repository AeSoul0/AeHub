/**
 * @file frontend/src/lib/time.ts
 * @description The times the backend sends (Z4): ISO 8601 in UTC, with their
 * offset ("+00:00" or "Z"). A time without one, from an older backend or an
 * older file, is UTC too, never the browser's local time.
 */

const ZONE = /([zZ]|[+-]\d{2}:?\d{2})$/;

/** Milliseconds since 1970 of a time from the backend; NaN when it is not a time. */
export function parseTime(value: string): number {
    const text = value.trim();
    return Date.parse(ZONE.test(text) ? text : `${text}Z`);
}

/** The same time as a Date (Invalid Date when it is not a time). */
export function timeOf(value: string): Date {
    return new Date(parseTime(value));
}

/** Render backend times in the browser's zone, keeping an unparseable value visible. */
export function formatTime(
    value: string | null | undefined,
    locale: string,
    options: Intl.DateTimeFormatOptions = {}
): string {
    if (!value) return "-";
    const date = timeOf(value);
    return Number.isNaN(date.getTime())
        ? value
        : date.toLocaleString(locale, {
              day: "2-digit",
              month: "2-digit",
              hour: "2-digit",
              minute: "2-digit",
              ...options,
          });
}

export function hourMinute(date: Date, locale: string): string {
    return date.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
}

/** Provider resets are Unix seconds or provider timestamps with their own time zone. */
export function clockTime(at: number | string, lang: string): string {
    const date = typeof at === "number" ? new Date(at * 1000) : new Date(at);
    return Number.isNaN(date.getTime()) ? "" : hourMinute(date, lang);
}
