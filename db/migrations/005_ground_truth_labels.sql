-- Delayed ground-truth labels for online evaluation. Idempotent; the Analyst API
-- also runs this at startup, so applying the file by hand is optional.
-- Only the monitoring report reads this table: scoring and the LLM never do.
CREATE TABLE IF NOT EXISTS ground_truth_labels (
  txn_id       TEXT PRIMARY KEY,
  is_fraud     BOOLEAN NOT NULL,
  label_source TEXT,
  observed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
