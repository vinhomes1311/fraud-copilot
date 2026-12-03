"""Async adapters for the team's contracts; facts are rendered from allowlisted evidence."""
import asyncio
import json
import math
import os
import time
from contextlib import nullcontext
from functools import partial

import httpx
from copilot.v2.vectors import normalize
from copilot.contracts import fields, number, validate_selection
from fraud_common.config import get_settings
from .llm_client import LLMResult
from .rag import Chunk
from .analyst_insights import brief_insights
from .brief_renderer import render_brief
from .narrative import brief_schema, prompt_payload, validate_rationales
from .playbook import KB_PATH, load_snapshot
from .prompts import BRIEF_SYSTEM_PROMPT

# A bounded vocabulary from Sparkov's merchant categories. Unknown text stays
# outside prompts, even when upstream labels its transaction payload "masked".
MERCHANT_CATEGORIES = frozenset({
    'entertainment', 'food_dining', 'gas_transport', 'grocery_net', 'grocery_pos',
    'health_fitness', 'home', 'kids_pets', 'misc_net', 'misc_pos', 'personal_care',
    'pharmacy', 'shopping_net', 'shopping_pos', 'travel', 'utilities'})
FEATURE_DESCRIPTIONS = {
    'amt': 'Provided transaction amount; currency not supplied',
    'dist_home_merchant_km': 'Home-to-merchant distance in km; not device location or travel speed',
    'txn_count_24h': 'Provided count of prior account transactions in the preceding 24 hours',
    'avg_amt_24h': 'Provided mean amount of prior 24-hour transactions; not a median',
    'amt_vs_avg_ratio': 'Provided amount-to-prior-24-hour-mean ratio; not a probability',
    'hour_of_day': 'Provided recorded transaction hour; timezone not supplied',
    'trans_count_1h': 'Provided count of prior account transactions in the preceding hour',
    'trans_count_7d': 'Provided count of prior account transactions in the preceding 7 days',
    'sum_amt_24h': 'Provided total amount of prior 24-hour transactions; not a mean',
    'avg_amt_7d': 'Provided mean amount of prior 7-day transactions; not a 24-hour mean',
    'std_amt_7d': 'Provided sample standard deviation of prior 7-day transaction amounts',
    'max_amt_7d': 'Provided maximum amount of prior 7-day transactions',
    'amt_to_avg_7d_ratio': 'Provided amount divided by (prior 7-day mean + 1); smoothed ratio, not a probability',
    'amt_to_max_7d_ratio': 'Provided amount divided by (prior 7-day maximum + 1); smoothed ratio, not a probability',
}
FEATURE_ALIASES = {
    'trans_count_24h': 'txn_count_24h',
    'customer_merchant_distance_km': 'dist_home_merchant_km',
    'transaction_hour': 'hour_of_day',
}


def canonical_features(raw):
    """Adapt equivalent ML field names without mixing historical windows."""
    features = dict(raw or {})
    for alias, name in FEATURE_ALIASES.items():
        if alias in features:
            if name in features and features[name] != features[alias]:
                raise ValueError('Conflicting equivalent feature values')
            features[name] = features[alias]
    return features


async def request(path, payload, *, http=None):
    base = os.getenv('OLLAMA_BASE_URL', 'http://127.0.0.1:11434').rstrip('/')
    # Deployment-owned endpoint only. No endpoint can be supplied by a job.
    try:
        transport = nullcontext(http) if http is not None else httpx.AsyncClient(
            timeout=get_settings().llm_job_timeout_s, follow_redirects=False)
        async with transport as client:
            response = await client.post(base + path, json=payload)
            response.raise_for_status()
            return response.json()
    except httpx.TimeoutException as exc:
        raise TimeoutError('Ollama timeout') from exc


class SemanticRetriever:
    def __init__(self, *, playbook=None, http=None):
        self.playbook = playbook if playbook is not None else load_snapshot(KB_PATH)
        self._request = partial(request, http=http) if http is not None else None
        self._document_texts = tuple(
            'title: ' + chunk['rule_code'] + ' | text: ' + chunk['text']
            for chunk in self.playbook.chunks)
        self.cache_ttl_s = float(os.getenv('OLLAMA_EMBED_CACHE_TTL_S', '300'))
        if not math.isfinite(self.cache_ttl_s) or self.cache_ttl_s < 0:
            raise ValueError('OLLAMA_EMBED_CACHE_TTL_S must be finite and non-negative')
        self._document_cache = None
        self._cache_lock = asyncio.Lock()

    async def retrieve_context(self, ctx, top_k=5):
        signals = [e["feature"] for e in ctx.get("explanations", [])]
        return await self.retrieve(signals, ctx["risk_level"], top_k, context=ctx)

    async def retrieve(self, signals, risk_level, top_k=5, context=None):
        names = {FEATURE_ALIASES.get(s, s) for s in signals}
        signals = [FEATURE_DESCRIPTIONS[s] for s in sorted(names) if s in FEATURE_DESCRIPTIONS]
        query = 'Review Kaggle Sparkov simulated transaction risk ' + str(risk_level) + '; signals: ' + ', '.join(signals)
        evidence = None
        if context is not None:
            evidence = project_evidence(context)
            query += '; facts: ' + '; '.join(v['text'] for k, v in evidence.items() if k.startswith('EV-FEATURE') or k.endswith('-GAP'))
        model = os.getenv('OLLAMA_EMBED_MODEL', 'embeddinggemma:300m')
        signature = (os.getenv('OLLAMA_BASE_URL', 'http://127.0.0.1:11434').rstrip('/'), model)
        documents, query_vector = await self._vectors(signature, 'task: search result | query: ' + query)
        ranked = sorted(zip(documents, self.playbook.chunks),
                        key=lambda pair: (-sum(a*b for a,b in zip(pair[0], query_vector)), pair[1]['id']))
        candidates = [c for _, c in ranked]
        if context is not None:
            from .retrieval_policy import rank_applicable
            candidates = rank_applicable(candidates, context, evidence=evidence)
        return [Chunk(section_id=c['section_id'], rule_code=c['rule_code'], text=c['text'])
                for c in candidates[:top_k]]

    def _cached_documents(self, signature):
        cached = self._document_cache
        if cached is not None and cached[0] == signature and time.monotonic() < cached[1]:
            return cached
        return None

    async def _embed(self, model, inputs):
        result = await (self._request or request)('/api/embed', {
            'model': model, 'input': inputs, 'truncate': False,
            'keep_alive': os.getenv('OLLAMA_EMBED_KEEP_ALIVE', '0')})
        vectors = [normalize(vector) for vector in result['embeddings']]
        if len(vectors) != len(inputs) or len({len(v) for v in vectors}) != 1:
            raise ValueError('Invalid embedding dimensions/count')
        return vectors

    async def _vectors(self, signature, query):
        model = signature[1]
        cached = self._cached_documents(signature)
        if cached is None:
            # Fill public playbook vectors once. Cache hits run case queries
            # outside the lock, and case vectors are never cached.
            async with self._cache_lock:
                cached = self._cached_documents(signature)
                if cached is None:
                    vectors = await self._embed(model, [*self._document_texts, query])
                    documents = vectors[:-1]
                    self._document_cache = (signature, time.monotonic() + self.cache_ttl_s, documents)
                    return documents, vectors[-1]
        documents = cached[2]
        try:
            vector, = await self._embed(model, [query])
            if len(documents[0]) != len(vector):
                raise ValueError('Invalid embedding dimensions/count')
        except ValueError:
            if self._document_cache is cached:
                self._document_cache = None
            raise
        return documents, vector


def project_evidence(ctx):
    """Exclude identifiers and arbitrary raw fields even if upstream calls them masked."""
    tx = ctx['transaction']
    features = canonical_features(ctx.get('features'))
    count, average = features.get('txn_count_24h'), features.get('avg_amt_24h')
    count_7d, average_7d, maximum_7d = (features.get(name) for name in
                                     ('trans_count_7d', 'avg_amt_7d', 'max_amt_7d'))
    for value in (count, average, count_7d, average_7d, maximum_7d):
        if value is not None:
            number(value)
    has_history = count is not None and count > 0
    has_baseline = has_history and average is not None and average > 0
    has_history_7d = count_7d is not None and count_7d > 0
    has_mean_7d = has_history_7d and average_7d is not None and average_7d > 0
    has_max_7d = has_history_7d and maximum_7d is not None and maximum_7d > 0
    unavailable = set()
    if not has_baseline:
        unavailable.update(('avg_amt_24h', 'amt_vs_avg_ratio'))
    if not has_mean_7d:
        unavailable.update(('avg_amt_7d', 'amt_to_avg_7d_ratio'))
    if not has_max_7d:
        unavailable.update(('max_amt_7d', 'amt_to_max_7d_ratio'))
    if not has_history_7d or count_7d < 2:
        unavailable.add('std_amt_7d')
    evidence = {}
    def add(key, value, description):
        number(value)
        evidence[key] = {'value': value, 'text': description + ': ' + str(value)}
    add('EV-AMOUNT', tx['amt'], 'Transaction amount (currency not supplied)')
    category = tx.get('category')
    if isinstance(category, str) and category in MERCHANT_CATEGORIES:
        evidence['EV-CATEGORY'] = {'value': category, 'text': 'Provided merchant category: ' + category}
    add('EV-RAW', ctx['raw_model_score'], 'Raw model score; not necessarily a probability')
    prob = ctx['calibrated_prob']
    if prob is not None:
        number(prob)
        if not 0 <= prob <= 1:
            raise ValueError('Invalid calibrated probability')
        add('EV-PROB', prob, 'Calibrated probability')
    if ctx['risk_level'] not in ('HIGH', 'MEDIUM', 'LOW'):
        raise ValueError('Invalid risk level')
    evidence['EV-ROUTE'] = {'value': ctx['risk_level'], 'text': 'Routing: ' + ctx['risk_level']}
    allowed = set(FEATURE_DESCRIPTIONS)
    if has_history:
        comparison = f"History comparison: {count} transactions in the last 24 hours"
        if has_baseline:
            comparison += f"; historical average amount {average:.2f}"
        add('EV-HISTORY', count, comparison)
    for key in sorted(allowed & features.keys()):
        if key in unavailable:
            continue  # SQL COALESCE 0 and fallback ratio 1 are not a baseline.
        add('EV-FEATURE-' + key, features[key], key + ' (provided feature); ' + FEATURE_DESCRIPTIONS[key])
    for i, factor in enumerate(ctx.get('explanations') or []):
        feature = FEATURE_ALIASES.get(factor['feature'], factor['feature'])
        if feature not in allowed:
            continue
        if feature in unavailable:
            continue  # Do not reintroduce a missing baseline through explanations.
        number(factor['value']); number(factor['contribution'])
        item = {'feature': feature, 'value': factor['value'], 'contribution': factor['contribution']}
        if factor.get('reason'):
            share = factor.get('share_pct')
            scale = f"{share:g}% of this transaction's total model evidence" if share is not None else 'share not supplied'
            item.update({key: factor[key] for key in ('label', 'display_value', 'reason', 'share_pct')
                         if factor.get(key) is not None})
            item['text'] = (f"{feature} = {factor.get('display_value') or factor['value']}; {factor['reason']}; "
                            f"TreeSHAP contribution {factor['contribution']:.3f} log-odds ({scale}). "
                            "This does not confirm fraud.")
        else:
            item['text'] = (f"{feature} = {factor['value']}; model contribution {factor['contribution']}; "
                            "method and scale not supplied. This does not confirm fraud.")
        evidence['EV-FACTOR-' + str(i)] = item
    evidence['EV-LIMIT'] = {'text': 'Model signals do not confirm fraud. Final decision belongs to the analyst. Checklist actions are team proposals based on playbook principles.'}
    if not has_history:
        evidence['EV-HISTORY-GAP'] = {'text': (
            'Prior-24-hour transaction count is recorded as zero, so no earlier transactions were recorded '
            'in this window and no 24-hour behavioral baseline can be established.'
            if count == 0 else
            'Prior-24-hour transaction count is absent: no positive count supplied and no 24-hour behavioral baseline can be established. Do not infer zero recorded activity.')}
    elif not has_baseline:
        evidence['EV-BASELINE-GAP'] = {'text': 'Prior 24-hour transaction count is positive, but no positive prior 24-hour mean amount is supplied; 24-hour amount comparisons cannot be established.'}
    if 'trans_count_7d' in features:
        if not has_history_7d:
            evidence['EV-HISTORY-7D-GAP'] = {'text': (
                'Prior-7-day transaction count is recorded as zero: no earlier transactions in this window. The count is NOT missing; an empty window supplies no behavioral comparison baseline.'
                if features.get('trans_count_7d') == 0 else
                'Prior-7-day transaction count is absent: no positive count supplied and no 7-day behavioral baseline can be established. Do not infer zero recorded activity.')}
        elif not has_mean_7d:
            evidence['EV-BASELINE-7D-GAP'] = {'text': 'Prior 7-day transaction count is positive, but no positive 7-day mean amount is supplied.'}
    if 'amt_to_max_7d_ratio' in features and not has_max_7d:
        evidence['EV-MAX-7D-GAP'] = {'text': 'No valid positive prior-7-day maximum with positive history count; maximum-ratio comparison is unavailable.'}
    return evidence


class OllamaClient:
    def __init__(self, *, max_tokens=None, playbook=None, http=None):
        if max_tokens is None:
            max_tokens = int(os.getenv('OLLAMA_MAX_COMPLETION_TOKENS', '1024'))
        if type(max_tokens) is not int or max_tokens <= 0:
            raise ValueError('Ollama max_tokens must be a positive integer')
        self.max_tokens = max_tokens
        self.playbook = playbook
        self._request = partial(request, http=http) if http is not None else None

    def model_name(self):
        model = os.environ.get('OLLAMA_MODEL')
        if not model:
            raise ValueError('OLLAMA_MODEL must name an installed model')
        return model

    def selection_schema(self, evidence, selected_chunks):
        return brief_schema(evidence, selected_chunks)

    def parse_selection(self, content, evidence):
        selection = json.loads(content)
        fields(selection, ('checklist_ids', 'rationales'))
        # Evidence completeness is owned by the renderer, not a copying task for
        # the model. Checklist validation below remains strict.
        return {'evidence_ids': list(evidence), 'checklist_ids': selection['checklist_ids']}, selection['rationales']

    def resolve_selection(self, content, schema, evidence, required):
        selection, raw = self.parse_selection(content, evidence)
        return selection['checklist_ids'], raw, None

    def format_rationales(self, raw, rules, evidence):
        return validate_rationales(raw, rules, evidence), 'llm'

    async def chat(self, model, schema, evidence, selected_chunks):
        return await (self._request or request)('/api/chat', {'model':model,'stream':False,'format':schema,
            'keep_alive': os.getenv('OLLAMA_KEEP_ALIVE', '10m'),
            'options':{'temperature':0,'num_predict':self.max_tokens}, 'messages':[
                {'role':'system','content':BRIEF_SYSTEM_PROMPT},
                {'role':'user','content':json.dumps(prompt_payload(evidence, selected_chunks),ensure_ascii=False)}]})

    async def generate(self, ctx, chunks):
        if self.playbook is None:
            self.playbook = load_snapshot(KB_PATH)
        selected_chunks = []
        for chunk in chunks:
            c = self.playbook.by_rule.get(chunk.rule_code)
            if c is None or c['section_id'] != chunk.section_id or c['text'] != chunk.text:
                raise ValueError('Retrieved chunk does not match approved playbook')
            selected_chunks.append(c)
        if not selected_chunks:
            raise ValueError('No playbook context')
        from .retrieval_policy import applicability, required_review_rules
        evidence = project_evidence(ctx)
        priorities = applicability(ctx, evidence=evidence)
        required = required_review_rules(ctx, evidence=evidence)
        if not required <= {c['id'] for c in selected_chunks}:
            raise ValueError('Required data-gap review missing from retrieved playbook')
        # Retrieval may be context-free or supplied by another retriever. Keep
        # inapplicable actions out of both the prompt and the constrained schema.
        selected_chunks = [c for c in selected_chunks if c['rule_code'] in priorities]
        if not selected_chunks:
            raise ValueError('No applicable playbook context')
        selected_chunks = [dict(c, selection_role=(
            'mandatory_gap' if c['id'] in required else
            'main_explanation' if priorities.get(c['id']) == 4 else
            'history_gap' if priorities.get(c['id']) == 3 else 'supporting'))
            for c in selected_chunks]
        schema = self.selection_schema(evidence, selected_chunks)
        model = self.model_name()
        result = await self.chat(model, schema, evidence, selected_chunks)
        if result.get('done') is not True or result.get('done_reason') == 'length':
            raise ValueError('Incomplete LLM response')
        counts = [result.get('prompt_eval_count'), result.get('eval_count')]
        if any(type(n) is not int or n < 0 for n in counts):
            raise ValueError('Missing/invalid token usage')
        rules, raw_rationales, insight = self.resolve_selection(result['message']['content'], schema, evidence, required)
        selection = {'evidence_ids': list(evidence), 'checklist_ids': rules}
        validate_selection(selection, evidence, selected_chunks)
        if not set(selection['checklist_ids']) <= priorities.keys():
            raise ValueError('Selected rule is not applicable to supplied evidence')
        if required and set(selection['checklist_ids']) != required:
            raise ValueError('Missing required exclusive data-gap review')
        rationales, origin = self.format_rationales(raw_rationales, rules, evidence)
        chosen = {c['id']:c for c in selected_chunks}
        actions = [chosen[i] for i in selection['checklist_ids']]
        brief = render_brief(evidence, actions, rationales=rationales, rationale_origin=origin,
                             insight=insight, insights=brief_insights(evidence, insight))
        return LLMResult(brief=brief,tokens_used=sum(counts),model_name=model,
                         system_prompt=self.system_prompt())

    def system_prompt(self):
        return BRIEF_SYSTEM_PROMPT
