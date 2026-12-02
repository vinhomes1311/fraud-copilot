"""LLM Module. >>> HÀM GIẢ <<<  Thay StubLLMClient bằng client gọi API/local LLM thật (giữ nguyên interface)."""
from __future__ import annotations

import asyncio
import hashlib
import random
from dataclasses import dataclass
from typing import Any, Protocol

from fraud_common.config import get_settings
from fraud_common.schemas import BriefContent, ChecklistItem, Citation

from .fallback import describe_signal, insights_from_context
from .rag import Chunk

PROMPT_VERSION = "grounded-kaggle-sparkov-v12-explained-brief-en"
GROUNDED_SELECTION_PROMPT_VERSION = "grounded-kaggle-sparkov-v32-selection-en"


@dataclass
class LLMResult:
    brief: BriefContent
    tokens_used: int
    model_name: str
    system_prompt: str | None = None

    @property
    def prompt_version(self):
        version = GROUNDED_SELECTION_PROMPT_VERSION if self.brief.rationale_origin == 'renderer' else PROMPT_VERSION
        if self.system_prompt is None:
            return version
        digest = hashlib.sha256(self.system_prompt.encode('utf-8')).hexdigest()
        return f"{version}#sha256:{digest}"


class LLMClient(Protocol):
    async def generate(self, ctx: dict[str, Any], chunks: list[Chunk]) -> LLMResult: ...


class StubLLMClient:
    async def generate(self, ctx: dict[str, Any], chunks: list[Chunk]) -> LLMResult:
        s = get_settings()
        await asyncio.sleep(s.llm_stub_latency_s)                  # giả lập độ trễ
        if random.random() < s.llm_stub_fail_rate:                  # giả lập lỗi để test breaker/fallback
            raise RuntimeError("stub LLM failure")
        tx = ctx["transaction"]
        brief = BriefContent(
            summary=(f"Transaction {ctx['txn_id']}, amount {tx.get('amt')} at {tx.get('merchant')} "
                     f"({tx.get('category')}), risk level {ctx['risk_level']} "
                     f"(probability {ctx['calibrated_prob']:.2f})."),
            key_signals=[describe_signal(e) for e in ctx["explanations"]],
            checklist=[ChecklistItem(step=i + 1, action=f"Review under rule {c.rule_code}: {c.text}",
                                     rule_code=c.rule_code) for i, c in enumerate(chunks)],
            citations=[Citation(section_id=c.section_id, rule_code=c.rule_code, quote=c.text[:80])
                       for c in chunks],
            source="llm",
            insights=insights_from_context(ctx),
        )
        tokens = (len(str(ctx)) + sum(len(c.text) for c in chunks)) // 4 + 300
        return LLMResult(brief=brief, tokens_used=tokens, model_name="stub-llm")


def get_llm_client(*, playbook=None, http=None) -> LLMClient:
    if get_settings().llm_provider == "stub":
        return StubLLMClient()
    if get_settings().llm_provider == "api":
        from .api_client import APIClient
        return APIClient(playbook=playbook, http=http)
    if get_settings().llm_provider == "ollama":
        from .local_integration import OllamaClient
        return OllamaClient(playbook=playbook, http=http)
    raise NotImplementedError("Chưa cấu hình LLM thật: thêm client mới vào llm_client.py")
