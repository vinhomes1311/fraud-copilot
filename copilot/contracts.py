"""Strict, allowlisted contract: no labels, arbitrary features, or PII."""
import hashlib
import json
import math


class ContractError(ValueError):
    pass


def fields(value, required, optional=()):
    if not isinstance(value, dict) or set(value) - set(required) - set(optional) or set(required) - set(value):
        raise ContractError("Missing or unexpected fields")


def text(value, maximum=120):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ContractError("Invalid text")
    return value


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ContractError("Expected finite number")
    return value


def fingerprint(obj):
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_selection(selection, evidence, chunks):
    fields(selection, ("evidence_ids", "checklist_ids"))
    for key, allowed in (("evidence_ids", set(evidence)), ("checklist_ids", {c["id"] for c in chunks})):
        values = selection[key]
        if not isinstance(values, list) or not values or any(not isinstance(v, str) for v in values):
            raise ContractError("Invalid selection")
        if len(values) != len(set(values)) or not set(values) <= allowed:
            raise ContractError("Unknown or duplicate citation")
    if set(selection["evidence_ids"]) != set(evidence) or len(selection["checklist_ids"]) > 3:
        raise ContractError("Missing evidence or too many checklist items")
