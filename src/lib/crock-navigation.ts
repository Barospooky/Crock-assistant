import { DateTime } from "luxon";

/** Deliberately narrow: never consume a command that also requests a write. */
export function crockNavigation(text: string, today: string): { day: string } | { error: string } | null {
  // Keep the existing plain recap question working; addressing Crock opens the GUI.
  if (/^what did i do\b/i.test(text.trim())) return null;
  const command = text.trim().replace(/^(?:hey\s+)?crock[\s,:.!]*/i, "").replace(/[?.!]+$/, "").trim();
  const match = command.match(/^(?:(?:please\s+)?(?:show|open)(?:\s+me)?\s+(?:(?:my|the)\s+)?(?:dashboard|activity|activities|what i did)|(?:i want to see\s+)(?:(?:my|the)\s+)?(?:dashboard|what i did)|what did i do)(?:\s+(?:for|on))?(?:\s+(.+))?$/i);
  if (!match) return null;
  const date = (match[1] || "today").toLowerCase().trim();
  const base = DateTime.fromISO(today, { zone: "UTC" });
  if (date === "today") return { day: today };
  if (date === "yesterday") return { day: base.minus({ days: 1 }).toISODate()! };
  if (/^\d{4}-\d{2}-\d{2}$/.test(date)) {
    const parsed = DateTime.fromISO(date, { zone: "UTC" });
    return parsed.isValid ? { day: date } : { error: "That date is invalid. Please use a date such as November 30, 2026." };
  }
  if (!/^(?:[a-z]+\s+\d{1,2}|\d{1,2}\s+[a-z]+)(?:,?\s+\d{4})?$/.test(date)) return null;
  const explicitYear = /\d{4}$/.test(date);
  const value = date.replace(",", "") + (explicitYear ? "" : ` ${base.year}`);
  for (const format of ["MMMM d yyyy", "MMM d yyyy", "d MMMM yyyy", "d MMM yyyy"]) {
    const parsed = DateTime.fromFormat(value, format, { locale: "en", zone: "UTC" });
    if (parsed.isValid) return { day: parsed.toISODate()! };
  }
  return { error: "I couldn't identify that date. Try November 30, 2026." };
}
