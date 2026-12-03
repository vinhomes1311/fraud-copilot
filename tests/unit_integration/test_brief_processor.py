"""Worker lifecycle tests with mocked external services; requires requirements.txt."""
import asyncio
from dataclasses import replace
import unittest
from unittest.mock import AsyncMock

from fraud_common.faults import InjectedFault
from fraud_common.schemas import JobEnvelope, BriefContent
from fraud_common.resilience import CircuitBreaker
from fraud_common.worker import NonRetryableError
from llm_worker.llm_client import LLMResult
from llm_worker.processor import BriefProcessor, CaseNotReady


class ProcessorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = AsyncMock()
        self.db.wexec.return_value = "UPDATE 1"
        self.db.rfetchrow.return_value = {
            "case_id": 1, "txn_id": "txn", "risk_level": "HIGH",
            "transaction": {"amt": 100}, "explanations": [],
        }
        self.processor = BriefProcessor(self.db)
        self.processor.retriever = AsyncMock()
        self.processor.retriever.retrieve.return_value = []
        self.processor.llm = AsyncMock()
        self.result = LLMResult(BriefContent(summary="test", key_signals=[], checklist=[], citations=[]),
                                tokens_used=10, model_name="test")
        self.processor.llm.generate.return_value = self.result
        self.env = JobEnvelope(job_type="generate_brief", trace_id="test", job_id="generation",
                               payload={"case_id": 1, "txn_id": "txn", "risk_level": "HIGH"})

    async def test_queued_low_jobs_are_skipped_without_calling_model_or_fallback(self):
        low = self.env.model_copy(update={"payload": {**self.env.payload, "risk_level": "LOW"}})
        await self.processor.handle(low)
        await self.processor.handle_dead(low, "visibility timeout expired")
        self.db.rfetchrow.assert_not_awaited()
        self.processor.llm.generate.assert_not_awaited()
        self.assertEqual(self.db.wexec.await_count, 2)
        for call in self.db.wexec.await_args_list:
            self.assertIn("status IN ('PENDING','RUNNING')", call.args[0])
            self.assertEqual(call.args[1:], (1, "generation", "SKIPPED"))

    async def test_stale_job_does_not_call_model(self):
        """#sym:test_stale_job_does_not_call_model
        Kiem tra: stale job khong goi model.
        @param Khong co tham so.
        Dung khi: job stale bi bo qua va model khong bi goi.
        Sai khi: model bi goi du job stale.
        """
        self.db.wexec.return_value = "UPDATE 0"
        await self.processor.handle(self.env)
        self.db.rfetchrow.assert_not_awaited()
        self.processor.llm.generate.assert_not_awaited()

    async def test_replica_lag_propagates_for_retry(self):
        """#sym:test_replica_lag_propagates_for_retry
        Kiem tra: replica lag duoc retry.
        @param Khong co tham so.
        Dung khi: loi replica lag duoc danh dau retryable.
        Sai khi: loi bi nuot hoac danh dau terminal.
        """
        self.db.rfetchrow.return_value = None
        with self.assertRaises(CaseNotReady):
            await self.processor.handle(self.env)
        self.processor.llm.generate.assert_not_awaited()

    async def test_retrieval_timeout_propagates_for_retry(self):
        """#sym:test_retrieval_timeout_propagates_for_retry
        Kiem tra: retrieval timeout duoc retry.
        @param Khong co tham so.
        Dung khi: timeout retrieval la retryable.
        Sai khi: timeout bi coi la success hoac dead ngay.
        """
        self.processor.retriever.retrieve.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await self.processor.handle(self.env)
        self.processor.llm.generate.assert_not_awaited()

    async def test_generation_timeout_propagates_for_retry(self):
        """#sym:test_generation_timeout_propagates_for_retry
        Kiem tra: generation timeout duoc retry.
        @param Khong co tham so.
        Dung khi: timeout generation la retryable.
        Sai khi: timeout bi nuot hoac hoan tat sai.
        """
        self.processor.llm.generate.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await self.processor.handle(self.env)
        self.assertEqual(self.db.wexec.await_count, 1)

    async def test_runtime_llm_fault_is_applied_before_generation(self):
        self.processor.llm_faults = AsyncMock()
        self.processor.llm_faults.inject.side_effect = InjectedFault("injected LLM service failure")
        with self.assertRaises(InjectedFault):
            await self.processor.handle(self.env)
        self.processor.llm_faults.inject.assert_awaited_once()
        self.processor.llm.generate.assert_not_awaited()

    async def test_runtime_llm_latency_is_included_in_stage_timeout(self):
        self.processor.s = replace(self.processor.s, llm_job_timeout_s=0.01)
        self.processor.llm_faults = AsyncMock()

        async def inject_delay():
            await asyncio.sleep(0.05)

        self.processor.llm_faults.inject.side_effect = inject_delay
        with self.assertRaises(TimeoutError):
            await self.processor.handle(self.env)
        self.processor.llm.generate.assert_not_awaited()

    async def test_token_budget_records_terminal_fallback(self):
        """#sym:test_token_budget_records_terminal_fallback
        Kiem tra: vuot token budget tao fallback terminal.
        @param Khong co tham so.
        Dung khi: fallback va token usage duoc ghi.
        Sai khi: job retry vo han hoac khong ghi fallback.
        """
        self.processor.s = replace(self.processor.s, brief_token_budget=1)
        with self.assertRaises(NonRetryableError):
            await self.processor.handle(self.env)
        args = self.db.wexec.await_args.args
        self.assertEqual(args[2], "FAILED")
        self.assertEqual(args[3]["source"], "rule_based")
        self.assertEqual(args[-1], "generation")

    async def test_visibility_timeout_is_classified_and_null_signals_supported(self):
        """#sym:test_visibility_timeout_is_classified_and_null_signals_supported
        Kiem tra: visibility timeout va null signals.
        @param Khong co tham so.
        Dung khi: timeout phan loai dung va null khong gay crash.
        Sai khi: timeout bi coi la success hoac null gay loi.
        """
        self.db.rfetchrow.return_value["explanations"] = None
        await self.processor.handle_dead(self.env, "visibility timeout expired")
        args = self.db.wexec.await_args.args
        self.assertEqual(args[2], "FAILED_TIMEOUT")
        self.assertEqual(args[3]["source"], "rule_based")

    async def test_circuit_breaker_open_uses_terminal_rule_fallback(self):
        self.processor.breaker = CircuitBreaker(failure_threshold=1, reset_after_s=60)
        self.processor.llm.generate.side_effect = TimeoutError("provider timeout")
        with self.assertRaises(TimeoutError):
            await self.processor.handle(self.env)
        self.assertTrue(self.processor.breaker.is_open)

        await self.processor.handle_dead(
            self.env,
            "CircuitOpenError: provider response SECRET-KEY PRIVATE-CANARY",
        )
        args = self.db.wexec.await_args.args
        self.assertEqual(args[2], "FAILED_TIMEOUT")
        self.assertEqual(args[6], "circuit_breaker_open")
        self.assertNotIn("SECRET", args[6])
        self.assertNotIn("PRIVATE", args[6])

    async def test_handle_dead_sanitizes_provider_and_connection_errors(self):
        cases = [
            ("LLM API HTTP 429 credit_balance_exhausted SECRET-KEY", "provider_quota_or_rate_limit"),
            ("ConnectError('PRIVATE-CANARY')", "provider_connection_failed"),
            ("Ollama timeout: PRIVATE-CANARY", "timeout"),
            ("RuntimeError('SECRET-KEY PRIVATE-CANARY')", "llm_generation_failed"),
        ]
        for error, expected in cases:
            with self.subTest(error=error):
                await self.processor.handle_dead(self.env, error)
                args = self.db.wexec.await_args.args
                self.assertEqual(args[6], expected)
                self.assertNotIn("SECRET", args[6])
                self.assertNotIn("PRIVATE", args[6])


if __name__ == "__main__":
    unittest.main()
