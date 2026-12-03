from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


class NoStoreStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        suffix = Path(path).suffix.lower()
        if suffix in {".css", ".js", ".html", ".json"}:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response
from prometheus_client import make_asgi_app
from redis.asyncio import Redis

from fraud_common.config import get_settings
from fraud_common.db import Database
from fraud_common.logging_utils import setup_logging
from fraud_common.queues import QUEUE_CASE_EVENTS, QUEUE_LLM_JOBS, QUEUE_ML_JOBS, ReliableQueue
from fraud_common.worker import run_consumer

from .events import handle_case_created
from .routes import admin, auth_routes, cases, demo, ingest, monitoring
from .state import state
from .auth import hash_password

BRIEF_FEEDBACK_MIGRATION = Path(__file__).resolve().parents[1] / "db/migrations/006_brief_feedback.sql"
ACCOUNT_MIGRATION = Path(__file__).resolve().parents[1] / "db/migrations/007_account_login_history.sql"
CASE_RUN_NUMBER_MIGRATION = Path(__file__).resolve().parents[1] / "db/migrations/009_case_run_number.sql"


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    setup_logging("analyst-api")
    state.settings = s
    state.redis = Redis.from_url(s.redis_url, decode_responses=True)
    state.db = Database(s.db_write_url, s.db_read_url)
    await state.db.connect()
    await state.db.wexec(
        """CREATE TABLE IF NOT EXISTS users (
             user_id BIGSERIAL PRIMARY KEY,
             username TEXT NOT NULL UNIQUE,
               email TEXT,
             display_name TEXT NOT NULL,
             password_hash TEXT NOT NULL,
             role TEXT NOT NULL DEFAULT 'analyst',
             active BOOLEAN NOT NULL DEFAULT true,
             email_verified BOOLEAN NOT NULL DEFAULT false,
             created_at TIMESTAMPTZ NOT NULL DEFAULT now()
           )""")
    await state.db.wexec("ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT")
    await state.db.wexec("ALTER TABLE users ALTER COLUMN email DROP NOT NULL")
    await state.db.wexec("ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT false")
    await state.db.wexec("CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique ON users (email) WHERE email IS NOT NULL")
    await state.db.wexec(
        """CREATE TABLE IF NOT EXISTS auth_tokens (
             token_hash TEXT PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
             purpose TEXT NOT NULL, expires_at TIMESTAMPTZ NOT NULL, used_at TIMESTAMPTZ
           )""")
    for username, display_name, password, role in (
        ("analyst1", "Analyst One", "analyst123", "analyst"),
        ("analyst2", "Analyst Two", "analyst123", "analyst"),
        ("lead1", "Risk Lead", "lead123", "risk_lead"),
        ("admin", "Administrator", "admin123", "admin"),
    ):
        await state.db.wexec(
            """INSERT INTO users (username, email, display_name, password_hash, role, email_verified)
               VALUES ($1, $2, $3, $4, $5, true)
               ON CONFLICT (username) DO UPDATE SET email=EXCLUDED.email, email_verified=true""",
            username, f"{username}@demo.local", display_name, hash_password(password), role)

    # Keep traceability and delayed-label schema compatible with existing databases.
    for statement in (
        "ALTER TABLE transactions ADD COLUMN IF NOT EXISTS data_version TEXT",
        "ALTER TABLE case_briefs ADD COLUMN IF NOT EXISTS playbook_version TEXT",
        "CREATE INDEX IF NOT EXISTS idx_scoring_scored_at ON scoring_results (scored_at DESC)",
        # Delayed ground-truth labels; same as db/migrations/005.
        """CREATE TABLE IF NOT EXISTS ground_truth_labels (
             txn_id TEXT PRIMARY KEY, is_fraud BOOLEAN NOT NULL, label_source TEXT,
             observed_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    ):
        await state.db.wexec(statement)
    await state.db.wexec(BRIEF_FEEDBACK_MIGRATION.read_text(encoding="utf-8"))
    await state.db.wexec(ACCOUNT_MIGRATION.read_text(encoding="utf-8"))
    await state.db.wexec(CASE_RUN_NUMBER_MIGRATION.read_text(encoding="utf-8"))

    state.ml_queue = ReliableQueue(state.redis, QUEUE_ML_JOBS)
    state.llm_queue = ReliableQueue(state.redis, QUEUE_LLM_JOBS)
    state.events_queue = ReliableQueue(state.redis, QUEUE_CASE_EVENTS, visibility_timeout_s=30, max_attempts=5)

    stop = asyncio.Event()
    tasks = [
        asyncio.create_task(run_consumer(state.events_queue, handle_case_created, concurrency=4, stop=stop)),
        asyncio.create_task(state.events_queue.reaper_loop(stop)),
        asyncio.create_task(state.ml_queue.gauge_loop(stop)),
        asyncio.create_task(state.llm_queue.gauge_loop(stop)),
        asyncio.create_task(demo.run_simulator(stop)),
        asyncio.create_task(monitoring.drift_loop(stop)),
        asyncio.create_task(demo.warm_label_cache()),
        asyncio.create_task(demo.ensure_demo_history()),
    ]
    try:
        yield
    finally:
        stop.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        await state.db.close()
        await state.redis.aclose()


app = FastAPI(title="Fraud Copilot - Analyst API", version="0.1.0", lifespan=lifespan)
app.include_router(auth_routes.router, prefix="/api/v1")
app.include_router(ingest.router, prefix="/api/v1")
app.include_router(cases.router, prefix="/api/v1")
app.include_router(admin.router, prefix="/api/v1")
app.include_router(demo.router, prefix="/api/v1")
app.include_router(monitoring.router, prefix="/api/v1")
app.mount("/metrics", make_asgi_app())
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


app.mount("/static", NoStoreStaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def dashboard():
    return FileResponse(STATIC_DIR / "index.html", headers={
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0",
    })


@app.get("/livez")
async def livez():
    return {"status": "ok"}


async def _ready_dependencies():
    dependencies = await monitoring.dependency_health()
    if any(check["status"] != "healthy" for check in dependencies.values()):
        raise HTTPException(status_code=503, detail={
            "status": "not_ready",
            "dependencies": dependencies,
        })
    return dependencies


@app.get("/readyz")
async def readyz():
    dependencies = await _ready_dependencies()
    return {"status": "ready", "dependencies": dependencies}


@app.get("/healthz", include_in_schema=False)
async def healthz():
    await _ready_dependencies()
    return {"status": "ok"}
