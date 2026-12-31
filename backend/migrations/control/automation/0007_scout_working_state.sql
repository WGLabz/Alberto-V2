-- Per-Scout cross-run working state notebook (capped at 1500 chars in ScoutService).
ALTER TABLE scouts ADD COLUMN working_state_md TEXT NOT NULL DEFAULT '';
ALTER TABLE scouts ADD COLUMN working_state_updated_at TEXT;
