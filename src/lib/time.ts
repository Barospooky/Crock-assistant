import { DateTime } from "luxon";
export function localDay(day: string, zone: string) {
  const start = DateTime.fromISO(day, { zone }).startOf("day");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || !start.isValid)
    throw new Error("Choose a valid date.");
  return { gte: start.toJSDate(), lt: start.plus({ days: 1 }).toJSDate() };
}
export function localInstant(value: string, zone: string) {
  const date = DateTime.fromISO(value, { zone });
  if (!date.isValid) throw new Error("Choose a valid date and time.");
  return date.toJSDate();
}
export function resolveDate(
  text: string,
  zone: string,
  now: DateTime = DateTime.now(),
) {
  const base = now.setZone(zone);
  const s = text.toLowerCase().trim();
  const relative = s.match(
    /^in\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|sixty)\s+(minute|hour)s?\.?$/,
  );
  if (relative) {
    const words: Record<string, number> = {
      one: 1,
      two: 2,
      three: 3,
      four: 4,
      five: 5,
      six: 6,
      seven: 7,
      eight: 8,
      nine: 9,
      ten: 10,
      fifteen: 15,
      twenty: 20,
      thirty: 30,
      sixty: 60,
    };
    const amount = words[relative[1]] ?? Number(relative[1]);
    if (!Number.isInteger(amount) || amount < 1 || amount > 10080)
      throw new Error(
        "Choose a positive relative reminder time within 10080 minutes or hours.",
      );
    const due = base.plus(
      relative[2] === "minute" ? { minutes: amount } : { hours: amount },
    );
    return { date: due.toISODate()!, instant: due.toISO()! };
  }
  let date = base.startOf("day");
  const iso = s.match(/\d{4}-\d{2}-\d{2}/)?.[0];
  if (iso) date = DateTime.fromISO(iso, { zone });
  else if (s.includes("yesterday")) date = date.minus({ days: 1 });
  else if (s.includes("tomorrow")) date = date.plus({ days: 1 });
  else {
    const days = [
      "monday",
      "tuesday",
      "wednesday",
      "thursday",
      "friday",
      "saturday",
      "sunday",
    ];
    const weekday = days.findIndex((d) => s.includes(d));
    if (weekday >= 0)
      date = date.plus({ days: (weekday + 1 - base.weekday + 7) % 7 });
    else if (
      !s.includes("today") &&
      !s.includes("morning") &&
      !s.includes("now")
    )
      throw new Error(
        "Please give a calendar date, today, tomorrow, or a weekday.",
      );
  }
  const clock =
    s.match(/\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b/) ??
    s.match(/\b(\d{1,2}):(\d{2})\b/);
  if (!date.isValid) throw new Error("Invalid calendar date.");
  if (!clock) {
    if (/\b(?:at|by)\s+\d|\b\d{1,2}\s*$/.test(s))
      throw new Error(
        "Please specify AM or PM, or use a 24-hour time such as 17:00.",
      );
    return { date: date.toISODate()!, instant: null };
  }
  let hour = Number(clock[1]);
  const minute = Number(clock[2] || 0);
  if (clock[3]) {
    if (hour < 1 || hour > 12) throw new Error("Invalid hour.");
    hour = (hour % 12) + (clock[3] === "pm" ? 12 : 0);
  }
  if (hour > 23 || minute > 59) throw new Error("Invalid time.");
  return {
    date: date.toISODate()!,
    instant: date.set({ hour, minute }).toISO()!,
  };
}
