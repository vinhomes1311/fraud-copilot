"""Cấu hình tập trung, đọc từ biến môi trường (không hard-code logic nghiệp vụ)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# Resolve from the project, independent of the current working directory.
# Environment variables supplied by the deployment always take precedence.
load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)


def _s(name: str, default: str) -> str:
    return os.getenv(name, default)


def _f(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def _i(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


@dataclass(frozen=True)
class Settings:
    service_name: str = _s("SERVICE_NAME", "service")
    metrics_port: int = _i("METRICS_PORT", 9100)
    prometheus_url: str = _s("PROMETHEUS_URL", "http://localhost:9090")

    # Hạ tầng
    redis_url: str = _s("REDIS_URL", "redis://localhost:6379/0")
    db_write_url: str = _s("DB_WRITE_URL", "postgresql://fraud:fraud@localhost:6432/fraud")
    db_read_url: str = _s("DB_READ_URL", "postgresql://fraud:fraud@localhost:6433/fraud")

    # Bảo mật
    jwt_secret: str = _s("JWT_SECRET", "dev-only-change-me")
    jwt_ttl_s: int = _i("JWT_TTL_S", 8 * 3600)
    simulator_api_key: str = _s("SIMULATOR_API_KEY", "dev-sim-key")
    pii_salt: str = _s("PII_SALT", "dev-salt")
    app_base_url: str = _s("APP_BASE_URL", "http://localhost:8080")
    smtp_host: str = _s("SMTP_HOST", "")
    smtp_port: int = _i("SMTP_PORT", 587)
    smtp_username: str = _s("SMTP_USERNAME", "")
    smtp_password: str = _s("SMTP_PASSWORD", "")
    smtp_from: str = _s("SMTP_FROM", "")
    google_client_id: str = _s("GOOGLE_CLIENT_ID", "")
    google_client_secret: str = _s("GOOGLE_CLIENT_SECRET", "")
    google_redirect_uri: str = _s("GOOGLE_REDIRECT_URI", "http://localhost:8080/api/v1/auth/google/callback")

    # Hàng đợi ML (Hot Path)
    max_ml_queue_depth: int = _i("MAX_ML_QUEUE_DEPTH", 5000)   # vượt -> API trả 429
    ml_concurrency: int = _i("ML_CONCURRENCY", 8)
    ml_job_timeout_s: float = _f("ML_JOB_TIMEOUT_S", 2.0)
    ml_visibility_timeout_s: float = _f("ML_VISIBILITY_TIMEOUT_S", 10.0)
    ml_max_attempts: int = _i("ML_MAX_ATTEMPTS", 3)
    threshold_cache_ttl_s: float = _f("THRESHOLD_CACHE_TTL_S", 30.0)
    model_artifact_path: str = _s("MODEL_ARTIFACT_PATH", "data/models/fraud_xgboost.joblib")
    model_required: bool = _s("MODEL_REQUIRED", "true").lower() == "true"
    # Scoring workers check the artifact file this often and swap in a new model
    # when it changes, so replacing the model needs no restart (0 = never reload).
    model_reload_interval_s: float = _f("MODEL_RELOAD_INTERVAL_S", 5.0)
    # Number of scoring-worker replicas the stack runs (docker-compose `replicas`).
    # Prometheus finds workers through Docker DNS, and a stopped container drops out
    # of DNS, so without this a dead worker would vanish instead of showing as down.
    expected_scoring_workers: int = _i("EXPECTED_SCORING_WORKERS", 2)
    enable_fault_lab: bool = _s("ENABLE_FAULT_LAB", "false").strip().lower() == "true"

    # Service fault injection (FR-07); runtime overrides are shared through Redis.
    fault_injection_enabled: bool = _s("FAULT_INJECTION_ENABLED", "true").lower() == "true"
    ml_fault_rate: float = _f("ML_FAULT_RATE", 0.0)
    ml_fault_latency_ms: float = _f("ML_FAULT_LATENCY_MS", 0.0)
    fault_cache_ttl_s: float = _f("FAULT_CACHE_TTL_S", 2.0)

    # Drift monitoring (FR-10)
    drift_monitor_interval_s: float = _f("DRIFT_MONITOR_INTERVAL_S", 60.0)
    # Delayed ground-truth labels: alert when Medium+High recall on labelled
    # traffic falls below this (test recall at the chosen thresholds is ~98%).
    online_recall_target: float = _f("ONLINE_RECALL_TARGET", 0.9)

    # Hàng đợi LLM (Cold Path)
    llm_concurrency: int = _i("LLM_CONCURRENCY", 2)
    llm_job_timeout_s: float = _f("LLM_JOB_TIMEOUT_S", 30.0)
    llm_visibility_timeout_s: float = _f("LLM_VISIBILITY_TIMEOUT_S", 120.0)
    llm_max_attempts: int = _i("LLM_MAX_ATTEMPTS", 3)
    brief_token_budget: int = _i("BRIEF_TOKEN_BUDGET", 5000)
    regen_limit_per_hour: int = _i("REGEN_LIMIT_PER_HOUR", 3)
    breaker_failure_threshold: int = _i("BREAKER_FAILURE_THRESHOLD", 5)
    breaker_reset_s: float = _f("BREAKER_RESET_S", 30.0)

    # Stub LLM (chỉ dùng khi chưa có LLM thật)
    llm_provider: str = _s("LLM_PROVIDER", "stub")
    llm_stub_latency_s: float = _f("LLM_STUB_LATENCY_S", 1.0)
    llm_stub_fail_rate: float = _f("LLM_STUB_FAIL_RATE", 0.0)

    def validate_llm_timeouts(self) -> None:
        # Retrieval and generation each have their own deadline; leave time for DB I/O.
        if self.llm_job_timeout_s <= 0 or self.llm_visibility_timeout_s <= 2 * self.llm_job_timeout_s + 10:
            raise ValueError("LLM_VISIBILITY_TIMEOUT_S must exceed 2 * LLM_JOB_TIMEOUT_S + 10")


@lru_cache
def get_settings() -> Settings:
    return Settings()
