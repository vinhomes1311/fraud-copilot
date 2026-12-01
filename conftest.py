import sys
import types
from pathlib import Path
import os
import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Mock optional heavyweight ML libraries if not present in the local runner environment
for mod_name in ("xgboost", "xgboost.core"):
    if mod_name not in sys.modules:
        try:
            __import__(mod_name)
        except ImportError:
            mod = types.ModuleType(mod_name)
            class MockXGBClassifier:
                pass
            mod.XGBClassifier = MockXGBClassifier
            sys.modules[mod_name] = mod


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Fail integration skips in CI instead of reporting a false green suite."""
    outcome = yield
    report = outcome.get_result()
    if (
        os.getenv("CI", "").lower() in {"1", "true", "yes"}
        and report.skipped
        and call.excinfo is not None
        and ("tests/e2e_smoke" in str(item.fspath) or "tests/unit_integration" in str(item.fspath))
        and "pipeline_features_inference" not in str(item.fspath)
        and "test_transaction_e2e.py" not in str(item.fspath)
    ):
        report.outcome = "failed"
        report.longrepr = ("integration dependency unavailable in CI", "CI_PROHIBITS_SKIPPED_INTEGRATION")
