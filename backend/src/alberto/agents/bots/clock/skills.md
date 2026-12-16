# Clock Bot Skills

- `set_alarm(label, time_hhmm, repeat_days, spoken_message, date_iso, timezone)`: Set a one-time or recurring alarm in 24-hour `HH:MM` format (e.g., `set_alarm("Gym", "06:30", "weekdays", "Time for gym")` or `set_alarm("Wake up", "07:00", "", "", "2026-12-17")`). `spoken_message` loops aloud on mobile until dismissed.
- `set_timer(label, duration_seconds, message)`: Start a one-shot countdown timer with an optional spoken announcement (e.g., `set_timer("Pasta", 600, "Turn off the pasta stove")`).
- `create_reminder(title, message, run_at_iso, cron_expr, timezone)`: Create a one-shot reminder (`run_at_iso`) or recurring reminder (`cron_expr`). Never use for alarms or timers.
- `list_reminders(kind, include_completed)`: List active/upcoming alarms, timers, and reminders (optional `kind`: `"alarm"`, `"timer"`, `"reminder"`, or `""` for all).
- `snooze_reminder(job_id, delay_seconds)`: Snooze an alarm, timer, or reminder by `delay_seconds` (default 300s = 5 min).
- `cancel_reminder(job_id)`: Cancel and delete an alarm, timer, or reminder.
