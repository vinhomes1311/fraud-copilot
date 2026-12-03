CREATE TABLE IF NOT EXISTS login_history (
  id BIGSERIAL PRIMARY KEY,
  username TEXT NOT NULL,
  role TEXT,
  success BOOLEAN NOT NULL,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_login_history_occurred_at
  ON login_history (occurred_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_login_history_username_occurred_at
  ON login_history (username, occurred_at DESC, id DESC);
