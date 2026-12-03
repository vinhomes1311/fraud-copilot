CREATE TABLE IF NOT EXISTS brief_feedback (
  id              BIGSERIAL PRIMARY KEY,
  case_id         BIGINT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  generation_id   TEXT NOT NULL,
  reviewer        TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
  helpful         BOOLEAN NOT NULL,
  issue_category  TEXT CHECK (issue_category IN ('INACCURATE', 'MISSING_CONTEXT', 'UNCLEAR', 'OTHER')),
  note            TEXT CHECK (char_length(note) <= 500),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (case_id, generation_id, reviewer),
  CHECK (
    (helpful AND issue_category IS NULL AND note IS NULL)
    OR (NOT helpful AND issue_category IS NOT NULL)
  )
);
