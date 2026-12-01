"""Playbook applicability rules; independent of benchmark references and case IDs."""
FEATURE_RULES = {
    'PB-08': 'amt_vs_avg_ratio', 'PB-09': 'trans_count_1h', 'PB-10': 'txn_count_24h',
    'PB-11': 'trans_count_7d', 'PB-13': 'avg_amt_7d', 'PB-14': 'amt_to_avg_7d_ratio',
    'PB-15': 'amt_to_max_7d_ratio', 'PB-16': 'std_amt_7d', 'PB-17': 'sum_amt_24h',
    'PB-18': 'dist_home_merchant_km', 'PB-19': 'hour_of_day',
}


def supports_weekly_count(count):
    """PB-11 requires positive recorded history; PB-12 covers an empty window."""
    return type(count) in (int, float) and count > 0


def applicability(ctx, *, evidence=None):
    from .local_integration import FEATURE_ALIASES, project_evidence
    if evidence is None:
        evidence = project_evidence(ctx)
    known = {k.removeprefix('EV-FEATURE-') for k in evidence if k.startswith('EV-FEATURE-')}
    explained = {FEATURE_ALIASES.get(e['feature'], e['feature']) for e in ctx.get('explanations', [])}
    count = evidence.get('EV-FEATURE-txn_count_24h', {}).get('value', 0)
    count7 = evidence.get('EV-FEATURE-trans_count_7d', {}).get('value', 0)
    priorities = {}
    for rule, feature in FEATURE_RULES.items():
        if feature in known and (rule != 'PB-11' or supports_weekly_count(count7)):
            priorities[rule] = 4 if feature in explained else 1
    if count <= 0:
        priorities['PB-06'] = 3
    elif 'EV-BASELINE-GAP' in evidence:
        priorities['PB-07'] = 3
    if 'trans_count_7d' in known and count7 <= 0:
        priorities['PB-12'] = 3
    if 'EV-BASELINE-7D-GAP' in evidence:
        priorities['PB-13'] = 3
    if 'trans_count_7d' in known and (count <= 0 < count7 or 'EV-BASELINE-GAP' in evidence):
        priorities['PB-24'] = 2
    if 'EV-CATEGORY' in evidence:
        priorities['PB-20'] = 1
    priorities['PB-21'] = 2 if ctx.get('calibrated_prob') is None else 0
    if ctx.get('calibrated_prob') is not None:
        priorities['PB-22'] = 0
    if explained:
        priorities['PB-23'] = 0
    # With LOW routing and no focal explanation, conservative review is itself
    # relevant context. Do not let incidental hour/category/count cards crowd it
    # out of a bounded context. This uses evidence, never benchmark references.
    routing_rule = 'PB-26' if ctx['risk_level'] == 'LOW' else 'PB-27'
    priorities[routing_rule] = 2 if ctx['risk_level'] == 'LOW' and not explained else 0
    if any(k.endswith('-GAP') for k in evidence):
        priorities['PB-28'] = 1
    if (explained & set(FEATURE_RULES.values())) - known:
        priorities['PB-28'] = 3
    # Broad principles remain available, but specific applicable cards rank first.
    priorities.update({f'PB-{i:02d}': 0 for i in range(1, 6)})
    priorities['PB-25'] = 0
    priorities['PB-29'] = 0
    return priorities


def required_review_rules(ctx, *, evidence=None):
    """Require data repair when the main maximum-ratio signal has no baseline."""
    from .local_integration import project_evidence
    explained = {e['feature'] for e in ctx.get('explanations', [])}
    if ('amt_to_max_7d_ratio' in explained and
            'EV-MAX-7D-GAP' in (evidence if evidence is not None else project_evidence(ctx))):
        return {'PB-28'}
    return set()


def rank_applicable(ranked, ctx, *, evidence=None):
    from .local_integration import project_evidence
    if evidence is None:
        evidence = project_evidence(ctx)
    priorities = applicability(ctx, evidence=evidence)
    for rule in required_review_rules(ctx, evidence=evidence):
        priorities[rule] = 5
    allowed = [c for c in ranked if c['rule_code'] in priorities]
    return sorted(allowed, key=lambda c: -priorities[c['rule_code']])


async def retrieve_context(retriever, ctx, top_k=5):
    signals = [e['feature'] for e in ctx.get('explanations', [])]
    method = getattr(type(retriever), 'retrieve_context', None)
    if method:
        return await method(retriever, ctx, top_k=top_k)
    return await retriever.retrieve(signals, ctx['risk_level'], top_k=top_k)
