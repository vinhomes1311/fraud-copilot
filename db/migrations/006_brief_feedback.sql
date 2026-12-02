CREATE TABLE IF NOT EXISTS brief_feedback (
  case_id     BIGINT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  generation  TEXT NOT NULL,
  reviewer    TEXT NOT NULL,
  useful      BOOLEAN NOT NULL,
  note        TEXT CHECK (length(note) <= 1000),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (case_id, generation, reviewer)
);
