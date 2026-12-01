"""RAG Module. >>> HÀM GIẢ <<<  Thay bằng truy vấn Vector Index (Common Fraud Investigation Playbook)."""
from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel

from .playbook import PlaybookSnapshot, load_snapshot


class Chunk(BaseModel):
    section_id: str
    rule_code: str
    text: str


class Retriever(Protocol):
    async def retrieve(self, signals: list[str], risk_level: str, top_k: int = 3) -> list[Chunk]: ...


_FAKE_PLAYBOOK = [
    Chunk(section_id="PB-2.1", rule_code="AMT-01",
          text="A transaction amount unusually large relative to account history requires verification of its origin."),
    Chunk(section_id="PB-3.2", rule_code="GEO-02",
          text="A large home-to-merchant distance calls for reviewing the possibility of card cloning."),
    Chunk(section_id="PB-4.1", rule_code="VEL-03",
          text="Many transactions within a short period are a signal of a possible velocity attack."),
    Chunk(section_id="PB-9.1", rule_code="ESC-01",
          text="High risk or unsuccessful verification requires escalation to the Risk Lead."),
]
_SIGNAL_TO_RULE = {"amt": "AMT-01", "dist_home_merchant_km": "GEO-02", "txn_count_24h": "VEL-03"}


class StubRetriever:
    async def retrieve(self, signals: list[str], risk_level: str, top_k: int = 3) -> list[Chunk]:
        wanted = {_SIGNAL_TO_RULE[s] for s in signals if s in _SIGNAL_TO_RULE}
        if risk_level == "HIGH":
            wanted.add("ESC-01")
        found = [c for c in _FAKE_PLAYBOOK if c.rule_code in wanted]
        return (found or _FAKE_PLAYBOOK[:1])[:top_k]


class ApprovedPlaybookRetriever:
    """Rank the full approved playbook by known feature terms; no embeddings."""
    def __init__(self, playbook: PlaybookSnapshot | None = None):
        from .local_integration import KB_PATH
        self.playbook = playbook if playbook is not None else load_snapshot(KB_PATH)

    async def retrieve_context(self, ctx, top_k=5):
        from .retrieval_policy import rank_applicable
        chunks = rank_applicable(self.playbook.chunks, ctx)
        return [Chunk(section_id=c['section_id'], rule_code=c['rule_code'], text=c['text'])
                for c in chunks[:top_k]]

    async def retrieve(self, signals, risk_level, top_k=5):
        from .local_integration import FEATURE_ALIASES, FEATURE_DESCRIPTIONS
        names = {FEATURE_ALIASES.get(s, s) for s in signals}
        names &= set(FEATURE_DESCRIPTIONS)
        ranked = sorted(self.playbook.chunks, key=lambda c: (-sum(name in c['text'] for name in names), c['id']))
        return [Chunk(section_id=c['section_id'], rule_code=c['rule_code'], text=c['text'])
                for c in ranked[:top_k]]


STUB_PLAYBOOK_VERSION = "stub-playbook@demo"


def playbook_version(retriever) -> str:
    """Identify the knowledge base behind a retriever (FR-08 traceability)."""
    if isinstance(retriever, StubRetriever):
        return STUB_PLAYBOOK_VERSION
    from .local_integration import KB_PATH
    return (getattr(retriever, 'playbook', None) or load_snapshot(KB_PATH)).version


def get_retriever(*, playbook=None, http=None) -> Retriever:
    import os
    from fraud_common.config import get_settings
    provider = get_settings().llm_provider
    if provider == 'stub':
        return StubRetriever()
    if provider not in ('api', 'ollama'):
        raise ValueError('Unknown LLM_PROVIDER')
    mode = os.getenv('LLM_RETRIEVER') or ('playbook' if provider == 'api' else 'ollama')
    if mode == 'ollama':
        from .local_integration import SemanticRetriever
        return SemanticRetriever(playbook=playbook, http=http)
    if mode == 'playbook':
        return ApprovedPlaybookRetriever(playbook)
    raise ValueError('LLM_RETRIEVER must be ollama or playbook')
