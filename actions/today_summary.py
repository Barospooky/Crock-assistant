"""actions/today_summary.py — Voice tool to inspect daily activity (today, yesterday, or any date)."""
from __future__ import annotations

from memory.daily_log import format_today_text, generate_ai_recap, get_today_summary, resolve_date


def today_summary(parameters: dict, player=None) -> str:
    p = parameters or {}
    day = resolve_date(p.get("date"))
    want_recap = bool(p.get("recap", False))
    summary = get_today_summary(day)
    if want_recap and not summary.get("recap"):
        summary["recap"] = generate_ai_recap(day)

    text = format_today_text(summary)
    opened = False
    if player is not None:
        try:
            if hasattr(player, "show_today"):
                player.show_today(day)
                opened = True
            else:
                player.show_content(f"ACTIVITY — {summary['date']}", text)
        except Exception:
            pass

    st = summary["stats"]
    detail = ", ".join(f"{a['app']} {a['duration']}" for a in summary["app_usage"][:8])
    chart = ("Today dashboard requested. " if opened else "") + (
        f"Colour bar charts by app and category are available. Top usage: {detail}. "
        if detail else "No app time recorded for this date yet. Charts appear after the first sample. ")
    return (
        chart + f"Activity for {summary['date']}: laptop time {st.get('laptop_time', '0s')} "
        f"(top app: {st.get('top_app', '—')}), {st['tasks_done']} tasks completed ({st['task_time']}), "
        f"{st['tools_run']} actions run, {st['reminders_fired']} reminders fired and "
        f"{st['reminders_upcoming']} upcoming."
        + (f" Recap: {summary['recap']}" if summary.get("recap") else "")
    )


TOOL = {
    "name": "today_summary",
    "description": (
        "Open colourful bar graphs of time spent in each app, site and category. Show the user's daily activity dashboard — tasks completed, time spent, "
        "actions performed, reminders fired and upcoming, and facts learned. "
        "Supports today, yesterday, or any past date (YYYY-MM-DD). "
        "Call when the user asks what they did today, yesterday, or on a specific date."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "date": {
                "type": "STRING",
                "description": "Date to inspect: 'today', 'yesterday', or 'YYYY-MM-DD'. Defaults to today.",
            },
            "recap": {
                "type": "BOOLEAN",
                "description": "True to generate a concise AI bullet recap if not cached yet.",
            },
        },
        "required": [],
    },
    "handler": today_summary,
}
