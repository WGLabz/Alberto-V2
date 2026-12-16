# Reminder Bot Skills

- `set_timer(label, duration_seconds)`: Start a one-shot countdown timer (e.g., `set_timer("Pasta", 600)` for 10 minutes).
- `create_reminder(title, message, run_at_iso, cron_expr, timezone)`: Create a one-shot reminder (`run_at_iso`) or recurring reminder (`cron_expr`).
- `list_reminders(include_completed)`: List active/upcoming timers and reminders with their IDs and fire times.
- `snooze_reminder(job_id, delay_seconds)`: Snooze a timer or reminder by `delay_seconds` (default 300s = 5 min).
- `cancel_reminder(job_id)`: Cancel and delete a timer or reminder.

