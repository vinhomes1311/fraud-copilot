-- Schema khởi tạo. Chủ sở hữu ghi:
--   scoring-worker : transactions, scoring_results, cases (tạo mới), unscored_queue
--   analyst-api    : case_actions, cases (đổi trạng thái), case_briefs (tạo PENDING), threshold_configs
--   llm-worker     : case_briefs (cập nhật kết quả)
--   analyst-api    : ground_truth_labels (nhãn thật về trễ, chỉ monitoring đọc)
--   audit_log      : append-only, mọi service được INSERT

CREATE TABLE users (
  user_id       BIGSERIAL PRIMARY KEY,
  username      TEXT NOT NULL UNIQUE,
  email         TEXT UNIQUE,
  display_name  TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL DEFAULT 'analyst',
  active        BOOLEAN NOT NULL DEFAULT true,
  email_verified BOOLEAN NOT NULL DEFAULT false,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE auth_tokens (
  token_hash TEXT PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  purpose TEXT NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  used_at TIMESTAMPTZ
);
CREATE TABLE login_history (
  id BIGSERIAL PRIMARY KEY,
  username TEXT NOT NULL,
  role TEXT,
  success BOOLEAN NOT NULL,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_login_history_occurred_at ON login_history (occurred_at DESC, id DESC);
CREATE INDEX idx_login_history_username_occurred_at
  ON login_history (username, occurred_at DESC, id DESC);

CREATE TABLE threshold_configs (
  version     SERIAL PRIMARY KEY,
  low_max     NUMERIC(5,4) NOT NULL,   -- prob <  low_max  -> LOW
  high_min    NUMERIC(5,4) NOT NULL,   -- prob >= high_min -> HIGH, còn lại MEDIUM
  active      BOOLEAN NOT NULL DEFAULT false,
  created_by  TEXT,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (low_max > 0 AND low_max <= high_min AND high_min < 1)
);
CREATE UNIQUE INDEX one_active_threshold ON threshold_configs (active) WHERE active;
-- Seed = recommended_triage of model xgb-20261121163243 (data/models/fraud_xgboost.json);
-- same values as xgb-20261119142500 (migration 003): retraining is deterministic.
INSERT INTO threshold_configs (low_max, high_min, active, created_by) VALUES (0.0040, 0.5000, true, 'seed');

CREATE TABLE transactions (
  txn_id          TEXT PRIMARY KEY,
  account_hash_id TEXT,
  payload_masked  JSONB NOT NULL,       -- đã bỏ/che PII, không có is_fraud
  txn_time        TIMESTAMPTZ,          -- NULL nếu giao dịch không hợp lệ
  trace_id        TEXT,
  data_version    TEXT,                 -- nguồn dữ liệu, vd fraudTest.csv@sha256:… (FR-08)
  received_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_txn_account_time ON transactions (account_hash_id, txn_time);

CREATE TABLE scoring_results (
  txn_id                   TEXT PRIMARY KEY REFERENCES transactions(txn_id),
  status                   TEXT NOT NULL,   -- SCORED | MANUAL_FALLBACK_UNSCORED
  raw_model_score          DOUBLE PRECISION,
  calibrated_prob          DOUBLE PRECISION,
  risk_level               TEXT,            -- LOW | MEDIUM | HIGH (NULL nếu unscored)
  model_version            TEXT,
  threshold_config_version INT,
  features                 JSONB,
  explanations             JSONB,
  validation_errors        JSONB,
  latency_ms               DOUBLE PRECISION,
  trace_id                 TEXT,
  scored_at                TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_scoring_summary ON scoring_results (status) INCLUDE (calibrated_prob, latency_ms);
CREATE INDEX idx_scoring_scored_at ON scoring_results (scored_at DESC);  -- cửa sổ giám sát drift

CREATE TABLE unscored_queue (            -- hàng đợi kiểm tra đặc biệt (FR-07)
  txn_id     TEXT PRIMARY KEY REFERENCES transactions(txn_id),
  reasons    JSONB NOT NULL,
  status     TEXT NOT NULL DEFAULT 'PENDING',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE cases (
  case_id     BIGSERIAL PRIMARY KEY,
  run_number  BIGSERIAL,                -- #1, #2, ... in the review queue (sequence cases_run_number_seq)
  txn_id      TEXT NOT NULL UNIQUE REFERENCES transactions(txn_id),
  risk_level  TEXT NOT NULL,
  status      TEXT NOT NULL DEFAULT 'OPEN',
  assigned_to TEXT,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_cases_queue ON cases (status, risk_level, created_at);
CREATE INDEX idx_cases_created ON cases (created_at, case_id);

CREATE TABLE case_briefs (
  case_id        BIGINT PRIMARY KEY REFERENCES cases(case_id),
  generation_id  TEXT,
  status         TEXT NOT NULL DEFAULT 'PENDING',  -- PENDING|RUNNING|READY|FAILED_TIMEOUT|FAILED
  brief          JSONB,
  citations      JSONB,
  attempts       INT NOT NULL DEFAULT 0,
  last_error     TEXT,
  model_name     TEXT,
  prompt_version TEXT,
  playbook_version TEXT,                           -- playbook dùng cho brief (FR-08)
  tokens_used    INT,
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE case_actions (
  id         BIGSERIAL PRIMARY KEY,
  case_id    BIGINT NOT NULL REFERENCES cases(case_id),
  actor      TEXT NOT NULL,
  role       TEXT NOT NULL,
  action     TEXT NOT NULL,
  note       TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_log (
  id        BIGSERIAL PRIMARY KEY,
  ts        TIMESTAMPTZ NOT NULL DEFAULT now(),
  actor     TEXT NOT NULL,
  event     TEXT NOT NULL,
  entity    TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  detail    JSONB,
  trace_id  TEXT
);
CREATE INDEX idx_audit_entity ON audit_log (entity, entity_id);

-- Nhãn thật (is_fraud) mô phỏng về trễ, chỉ dùng để đánh giá online. Scoring và
-- LLM KHÔNG đọc bảng này. Không có FK: nhãn có thể đến trước khi giao dịch được ghi.
CREATE TABLE ground_truth_labels (
  txn_id       TEXT PRIMARY KEY,
  is_fraud     BOOLEAN NOT NULL,
  label_source TEXT,
  observed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
