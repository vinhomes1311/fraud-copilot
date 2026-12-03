-- Model xgb-20261203101721 adds the card's previous-transaction features
-- (prev_amt, amt_to_prev_ratio, time_since_prev2_sec, prev_merchant_distance_km,
-- speed_from_prev_kmh), drops transaction_month/transaction_day and trains with
-- subsample = colsample_bytree = 1.0. Its `recommended_triage`
-- (data/models/fraud_xgboost.json, calibrated scale):
--   HIGH   : prob >= 0.50   (F1-optimal threshold on validation)
--   MEDIUM : prob >= 0.004  (review queue ~1% of validation traffic)
-- Deploy the new model artifact together with this migration: the previous
-- model's probabilities are not on the same scale.
-- Fresh databases already get these values from db/init.sql.
BEGIN;
UPDATE threshold_configs SET active = false WHERE active;
INSERT INTO threshold_configs (low_max, high_min, active, created_by)
VALUES (0.0040, 0.5000, true, 'migration:xgb-20261203101721');
COMMIT;
