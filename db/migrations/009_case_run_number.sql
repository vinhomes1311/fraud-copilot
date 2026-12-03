-- Store the case run number (#1, #2, ... shown in the review queue) instead of
-- computing row_number() over every case on each request. With ~200k simulator
-- cases that window ran on every page load and pushed /cases past the 5 s
-- nginx timeout.
-- Existing cases keep the number the old query gave them (order by created_at,
-- case_id); new cases take the next value from the sequence.
-- Idempotent: analyst-api also runs this file at startup.
CREATE SEQUENCE IF NOT EXISTS cases_run_number_seq;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS run_number BIGINT;
UPDATE cases c
SET run_number = n.rn
FROM (SELECT case_id, row_number() OVER (ORDER BY created_at, case_id) AS rn FROM cases) n
WHERE c.case_id = n.case_id AND c.run_number IS NULL;
SELECT setval('cases_run_number_seq', (SELECT coalesce(max(run_number), 0) + 1 FROM cases), false);
ALTER TABLE cases ALTER COLUMN run_number SET DEFAULT nextval('cases_run_number_seq');
ALTER SEQUENCE cases_run_number_seq OWNED BY cases.run_number;
ALTER TABLE cases ALTER COLUMN run_number SET NOT NULL;
-- Newest-first queue pages read this index backwards and stop after LIMIT rows.
CREATE INDEX IF NOT EXISTS idx_cases_created ON cases (created_at, case_id);
-- The queue header averages model probability and latency over scored rows; this
-- index lets that run as an index-only scan instead of reading every JSON column.
CREATE INDEX IF NOT EXISTS idx_scoring_summary
  ON scoring_results (status) INCLUDE (calibrated_prob, latency_ms);
