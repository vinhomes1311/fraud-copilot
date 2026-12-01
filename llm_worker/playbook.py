"""An approved playbook and the identity of the exact bytes it came from."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from copilot.v2.knowledge import validate

KB_PATH = Path(__file__).resolve().parents[1] / 'knowledge/common_playbook.json'


@dataclass(frozen=True)
class PlaybookSnapshot:
    version: str
    chunks: tuple[Mapping[str, str], ...]
    by_rule: Mapping[str, Mapping[str, str]]


def load_snapshot(path: Path) -> PlaybookSnapshot:
    raw = path.read_bytes()
    playbook = validate(json.loads(raw.decode('utf-8')))
    chunks = tuple(MappingProxyType(chunk) for chunk in playbook['chunks'])
    by_rule = {chunk['rule_code']: chunk for chunk in chunks}
    if len(by_rule) != len(chunks):
        raise ValueError('Duplicate playbook rule code')
    digest = hashlib.sha256(raw).hexdigest()[:12]
    version = f"{playbook['document_id']}@{playbook['version']}#sha256:{digest}"
    return PlaybookSnapshot(version, chunks, MappingProxyType(by_rule))
