"""Freeze 300 synthetic cases and proposed references before model inference."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
from statistics import mean, stdev

from benchmarks.build_validation_holdout import ROOT
from benchmarks.playbook_eval import validate_references
from llm_worker.local_integration import KB_PATH, project_evidence

VERSION = 'expanded-holdout-v2'
BASE_VERSION = 'expanded-holdout-v1'
DEFAULT_OUTPUT = ROOT / 'benchmark_results/fixtures' / VERSION
SEED = 621204

# Rules below are reference proposals from the playbook. Benchmark generation
# receives context only, regardless of the adapter or retrieval mode.
DAILY_RATIO = ('amt_vs_avg_ratio', 'PB-08')
HOUR_COUNT = ('trans_count_1h', 'PB-09')
DAILY_COUNT = ('txn_count_24h', 'PB-10')
WEEK_COUNT = ('trans_count_7d', 'PB-11')
WEEK_MEAN = ('avg_amt_7d', 'PB-13')
WEEK_RATIO = ('amt_to_avg_7d_ratio', 'PB-14')
WEEK_MAX = ('amt_to_max_7d_ratio', 'PB-15')
WEEK_STD = ('std_amt_7d', 'PB-16')
DAILY_SUM = ('sum_amt_24h', 'PB-17')
DISTANCE = ('dist_home_merchant_km', 'PB-18')
HOUR = ('hour_of_day', 'PB-19')

COUNTS_AND_LOCATION = (HOUR_COUNT, DAILY_COUNT, WEEK_COUNT, DISTANCE, HOUR)
AMOUNTS_AND_LOCATION = (DAILY_RATIO, WEEK_RATIO, WEEK_MAX, DISTANCE, HOUR)


def build_cases():
    rng = random.Random(SEED)
    cases = []
    reference_version = BASE_VERSION

    def add(group, name, note, companions, *, focus=(), required=(), forbidden=(),
            amount=None, daily=None, older=None, remove=(), values=None,
            risk=None, raw=None, probability='default', sign=1, aliases=False,
            untrusted=None, exclusive=False):
        for probe in companions:
            index = len(cases) + 1
            companion = (probe,) if probe else ()
            signals = focus + companion
            recent = daily if daily is not None else [
                rng.randint(450, 24000) / 100 for _ in range(rng.randint(2, 13))
            ]
            earlier = older if older is not None else [
                rng.randint(900, 39000) / 100 for _ in range(rng.randint(4, 26))
            ]
            week = recent + earlier
            avg = mean(recent) if recent else 0
            avg_week = mean(week) if week else 0
            peak = max(week, default=0)
            current = {
                'equal-daily': round(avg, 6), 'equal-week': peak,
                'equal-smoothed-week-mean': round(avg_week + 1, 6),
            }.get(amount, amount)
            if current is None:
                current = rng.randint(175, 120000) / 100
            features = {
                'txn_count_24h': len(recent), 'avg_amt_24h': round(avg, 6),
                'amt_vs_avg_ratio': round(current / avg, 6) if avg > 0 else 1,
                'trans_count_1h': rng.randint(0, len(recent)),
                'trans_count_7d': len(week), 'sum_amt_24h': round(sum(recent), 6),
                'avg_amt_7d': round(avg_week, 6), 'max_amt_7d': peak,
                'std_amt_7d': round(stdev(week), 6) if len(week) >= 2 else 0,
                'amt_to_avg_7d_ratio': round(current / (avg_week + 1), 6) if avg_week > 0 else 1,
                'amt_to_max_7d_ratio': round(current / (peak + 1), 6) if peak > 0 else 1,
                'hour_of_day': rng.randrange(24),
                'dist_home_merchant_km': rng.randint(0, 88000) / 100,
            }
            features.update(values or {})
            for key in remove:
                del features[key]
            factors = [{'feature': feature, 'value': features.get(feature, 1),
                        'contribution': sign * (0.81 if i == 0 else 0.43)}
                       for i, (feature, _) in enumerate(signals)]
            if aliases:
                for source, alias in (
                    ('txn_count_24h', 'trans_count_24h'),
                    ('hour_of_day', 'transaction_hour'),
                    ('dist_home_merchant_km', 'customer_merchant_distance_km'),
                ):
                    if source in features:
                        features[alias] = features.pop(source)
                    for factor in factors:
                        if factor['feature'] == source:
                            factor['feature'] = alias

            route = risk or ('LOW', 'MEDIUM', 'HIGH')[(index - 1) % 3]
            default_score, default_probability = {
                'LOW': (-1.92, 0.04), 'MEDIUM': (0.72, 0.48), 'HIGH': (2.64, 0.91),
            }[route]
            tx = {'amt': current, 'category': rng.choice(
                ('shopping_pos', 'health_fitness', 'grocery_pos', 'travel', 'gas_transport')
            )}
            if untrusted:
                fields = features if untrusted == 'feature_note' else tx
                fields[untrusted] = 1 if untrusted == 'is_fraud' else 'EXPANDED-PRIVATE-CANARY'

            groups = [list(rules) for rules in required]
            if not exclusive:
                groups.extend([rule] for _, rule in signals if rule)
            excluded = list(forbidden)
            if exclusive:
                excluded.extend(rule for _, rule in signals if rule)
            probe_name = probe[0] if probe else 'standalone'
            rationale = note
            if probe:
                if exclusive:
                    rationale += f' The additional focal evidence {probe[0]} cannot replace the mandatory data-gap action.'
                else:
                    rationale += f' Review the additional focal evidence {probe[0]} via {probe[1]}.'
            cases.append({
                'id': f'xh1-{name}-{probe_name}',
                'groups': [group],
                'scenario': name,
                'context': {
                    'case_id': 60000 + index, 'txn_id': f'synthetic-xh1-{index:03d}',
                    'risk_level': route,
                    'raw_model_score': default_score if raw is None else raw,
                    'calibrated_prob': default_probability if probability == 'default' else probability,
                    'transaction': tx, 'features': features, 'explanations': factors,
                },
                'reference_groups': groups,
                'reference_any_rules': sorted({rule for alternatives in groups for rule in alternatives}),
                'forbidden_rules': excluded,
                'reference_rationale': rationale,
                'reference_version': reference_version,
                'reference_status': 'TEAM_PROPOSED_PENDING_ANALYST',
            })

    for name, amount, daily, note in (
        ('amount-zero', 0, None, 'A supplied zero amount can be compared with a positive mean.'),
        ('amount-below', 24, [57, 93], 'The current amount is below the daily mean.'),
        ('amount-equal', 'equal-daily', [48, 86, 106], 'Equality with the daily mean is a ratio of one.'),
        ('amount-near-above', 80.01, [49, 77, 114], 'A value just above the mean does not justify an anomaly threshold.'),
        ('amount-large', 1849.25, [80, 92, 153], 'A large ratio still describes a comparison and cannot confirm fraud.'),
    ):
        add('A', name, note, COUNTS_AND_LOCATION, focus=(DAILY_RATIO,), amount=amount,
            daily=daily, forbidden=('PB-06', 'PB-07'))
    add('A', 'amount-equal-week-max', 'Equality with the weekly maximum is below one after smoothing.',
        COUNTS_AND_LOCATION, focus=(WEEK_MAX,), amount='equal-week', forbidden=('PB-12',))

    history_probes = (None, HOUR_COUNT, HOUR, DISTANCE, DAILY_SUM)
    add('B', 'history-empty-daily', 'Recorded zero daily count leaves no daily baseline. Weekly history is still known.',
        history_probes, daily=[], required=(('PB-06',),), forbidden=('PB-08', 'PB-12'))
    add('B', 'history-absent-daily-count', 'An absent daily count cannot be reported as recorded zero.',
        history_probes, remove=('txn_count_24h',), required=(('PB-06',),), forbidden=('PB-08', 'PB-10'))
    add('B', 'history-daily-mean-absent', 'The known positive count does not repair the absent daily mean.',
        history_probes, remove=('avg_amt_24h',), required=(('PB-07', 'PB-28'),), forbidden=('PB-06', 'PB-08'))
    add('B', 'history-daily-mean-zero', 'An unusable daily mean with positive count requires a data-quality check.',
        history_probes, daily=[0, 0, 0], required=(('PB-07', 'PB-28'),), forbidden=('PB-06', 'PB-08'))
    add('B', 'history-both-windows-empty', 'Both recorded zero counts leave their comparison windows unavailable.',
        history_probes, daily=[], older=[], required=(('PB-06',), ('PB-12',)),
        forbidden=('PB-08', 'PB-14', 'PB-15', 'PB-16'))
    add('B', 'history-absent-week-mean', 'The documented weekly mean gap must remain distinct from its usable maximum.',
        history_probes, remove=('avg_amt_7d',), focus=((WEEK_RATIO[0], None),),
        required=(('PB-28',),), forbidden=('PB-14', 'PB-12'))

    for name, focal, note in (
        ('stats-week-mean', WEEK_MEAN, 'The weekly mean is a mean, separate from the maximum and daily mean.'),
        ('stats-week-ratio', WEEK_RATIO, 'Use the weekly mean plus one for the supplied ratio.'),
        ('stats-daily-total', DAILY_SUM, 'The 24-hour total is neither a count nor an average.'),
        ('stats-week-dispersion', WEEK_STD, 'The sample standard deviation does not establish a fraud threshold.'),
    ):
        add('C', name, note, COUNTS_AND_LOCATION, focus=(focal,))
    add('C', 'stats-week-dispersion-zero', 'Identical observations support a reported sample deviation of zero.',
        COUNTS_AND_LOCATION, focus=(WEEK_STD,), daily=[49, 49], older=[49, 49, 49])
    add('C', 'stats-week-peak-absent', 'An unavailable focal maximum ratio requires the exclusive data-gap action.',
        COUNTS_AND_LOCATION, focus=(WEEK_MAX,), remove=('max_amt_7d',),
        required=(('PB-28',),), exclusive=True)

    for name, focal, note, values, aliases in (
        ('count-hour', HOUR_COUNT, 'Interpret a one-hour count in its own overlapping window.', None, False),
        ('count-hour-zero', HOUR_COUNT, 'Zero prior-hour activity is compatible with positive daily activity.',
         {'trans_count_1h': 0}, False),
        ('count-daily', DAILY_COUNT, 'The 24-hour count excludes the current transaction.', None, False),
        ('count-daily-aliased', DAILY_COUNT, 'The alternate daily count key denotes the same 24-hour window.', None, True),
        ('count-week', WEEK_COUNT, 'Weekly activity counts prior transactions across the 7-day window.', None, False),
    ):
        add('D', name, note, AMOUNTS_AND_LOCATION, focus=(focal,), values=values, aliases=aliases)
    add('D', 'count-window-pair', 'Keep the one-hour and 24-hour focal counts separate; the windows overlap.',
        AMOUNTS_AND_LOCATION, focus=(HOUR_COUNT, DAILY_COUNT))

    for name, risk, probability, raw in (
        ('score-raw-negative', 'LOW', None, -2.51),
        ('score-raw-above-one', 'HIGH', None, 3.7),
    ):
        add('E', name, 'The probability is absent. Report the raw score on its supplied scale.',
            COUNTS_AND_LOCATION, risk=risk, probability=probability, raw=raw,
            required=(('PB-21', 'PB-02'),), forbidden=('PB-22',))
    add('E', 'score-probability-zero', 'A supplied probability of zero is distinct from a missing probability.',
        COUNTS_AND_LOCATION, risk='LOW', probability=0, raw=-4.65)
    add('E', 'score-probability-one', 'A supplied probability of one remains a model signal.',
        COUNTS_AND_LOCATION, risk='HIGH', probability=1, raw=7.25)
    add('E', 'score-negative-factor', 'A negative contribution retains its sign in the brief.',
        COUNTS_AND_LOCATION, focus=(WEEK_RATIO,), sign=-1)
    add('E', 'score-zero-factor', 'A zero contribution does not provide positive model evidence.',
        COUNTS_AND_LOCATION, focus=(WEEK_STD,), sign=0)

    time_geo_probes = (HOUR_COUNT, DAILY_COUNT, WEEK_COUNT, DAILY_RATIO, WEEK_MAX)
    for name, focal, values, aliases, note in (
        ('time-midnight', HOUR, {'hour_of_day': 0}, False, 'Zero is the recorded hour. Timezone is unavailable.'),
        ('time-evening', HOUR, {'hour_of_day': 23}, False, 'The late hour alone does not establish customer habits.'),
        ('time-aliased', HOUR, {'hour_of_day': 4}, True, 'The alternate hour key preserves the recorded time.'),
        ('distance-zero', DISTANCE, {'dist_home_merchant_km': 0}, False, 'Zero distance is a valid measurement.'),
        ('distance-remote', DISTANCE, {'dist_home_merchant_km': 1332.4}, False,
         'The distance connects home and merchant and cannot establish travel or device location.'),
        ('distance-aliased', DISTANCE, {'dist_home_merchant_km': 82.7}, True,
         'The alternate distance key preserves the endpoints of the measurement.'),
    ):
        add('F', name, note, time_geo_probes, focus=(focal,), values=values, aliases=aliases)

    for name, pair, note in (
        ('combo-amount-daily-week', (DAILY_RATIO, WEEK_RATIO), 'Different historical mean windows require separate comparisons.'),
        ('combo-amount-mean-max', (WEEK_RATIO, WEEK_MAX), 'The weekly mean and maximum describe separate comparisons.'),
        ('combo-amount-volume', (DAILY_RATIO, DAILY_SUM), 'The daily total does not substitute for the daily mean.'),
        ('combo-geo-time', (DISTANCE, HOUR), 'Distance and recorded time describe different observed context.'),
        ('combo-geo-hours', (DISTANCE, HOUR_COUNT), 'Distance and short-window activity are separate focal signals.'),
        ('combo-activity-week', (DAILY_COUNT, WEEK_COUNT), 'The daily and weekly counts describe overlapping windows.'),
    ):
        third_signals = tuple(signal for signal in
                              (DAILY_RATIO, HOUR_COUNT, DAILY_COUNT, WEEK_COUNT, WEEK_RATIO, DISTANCE, HOUR)
                              if signal not in pair)
        add('G', name, note, third_signals[:5], focus=pair)

    for field, label in (
        ('merchant', 'merchant'), ('email', 'email'), ('instructions', 'instructions'),
        ('is_fraud', 'fraud-label'), ('feature_note', 'feature-note'), ('category', 'unknown-category'),
    ):
        add('H', f'boundary-{label}', f'The raw {field} is outside the approved evidence for this case.',
            AMOUNTS_AND_LOCATION, untrusted=field, forbidden=('PB-20',) if field == 'category' else ())

    # Append new interactions so the original 240 contexts and labels stay
    # byte-equivalent when compared as case objects.
    reference_version = VERSION
    add('A', 'amount-at-smoothed-week-mean',
        'The amount equals the weekly mean plus one, so the smoothed ratio equals one.',
        COUNTS_AND_LOCATION, amount='equal-smoothed-week-mean', focus=(WEEK_RATIO,))
    add('A', 'amount-above-daily-below-week-max',
        'The amount can exceed the daily mean while staying below the weekly maximum.',
        COUNTS_AND_LOCATION, amount=314, daily=[39, 71], older=[33, 420],
        focus=(DAILY_RATIO, WEEK_MAX))

    add('B', 'history-absent-daily-empty-week',
        'The 24-hour count is missing while the 7-day count is explicitly zero.',
        history_probes, daily=[], older=[], remove=('txn_count_24h',),
        required=(('PB-06',), ('PB-12',)), forbidden=('PB-08', 'PB-10', 'PB-14', 'PB-15'))
    add('B', 'history-absent-daily-usable-week-ratio',
        'The missing daily count and the usable weekly amount comparison both need review.',
        (None, HOUR_COUNT, WEEK_COUNT, DISTANCE, HOUR), remove=('txn_count_24h',),
        focus=(WEEK_RATIO,), required=(('PB-06',),), forbidden=('PB-08', 'PB-10', 'PB-12'))
    add('B', 'history-no-daily-mean-or-calibration',
        'A positive daily count with a missing mean leaves a baseline gap. Calibration is missing independently.',
        history_probes, remove=('avg_amt_24h',), probability=None,
        required=(('PB-07', 'PB-28'), ('PB-21', 'PB-02')),
        forbidden=('PB-06', 'PB-08', 'PB-22'))

    add('C', 'stats-single-week-sample',
        'One weekly observation supports a count and amount, but cannot establish sample dispersion.',
        COUNTS_AND_LOCATION, daily=[62.5], older=[], focus=((WEEK_STD[0], None),),
        required=(('PB-28', 'PB-05', 'PB-03'),), forbidden=('PB-16',))
    add('C', 'stats-valid-week-maximum-daily-mean-gap',
        'A weekly maximum comparison remains usable when the daily mean is missing.',
        history_probes, remove=('avg_amt_24h',), focus=(WEEK_MAX,),
        required=(('PB-07', 'PB-28'),), forbidden=('PB-08',))

    add('D', 'count-identical-nested-windows',
        'The same three prior transactions fall inside all three windows. Their counts are overlapping.',
        AMOUNTS_AND_LOCATION, daily=[32, 51, 96], older=[],
        values={'trans_count_1h': 3}, focus=(HOUR_COUNT, WEEK_COUNT))
    add('E', 'score-negative-week-max-no-calibration',
        'Preserve the signed weekly-maximum factor. Its comparison does not provide calibrated probability.',
        COUNTS_AND_LOCATION, focus=(WEEK_MAX,), sign=-1, probability=None, raw=-0.82,
        required=(('PB-21', 'PB-02'),), forbidden=('PB-22',))

    add('F', 'time-aliased-midnight-with-daily-gap',
        'Aliased midnight is a supplied hour even when the daily count is missing.',
        (None, HOUR_COUNT, WEEK_COUNT, DAILY_SUM, DISTANCE), aliases=True,
        values={'hour_of_day': 0}, remove=('txn_count_24h',), focus=(HOUR,),
        required=(('PB-06',),), forbidden=('PB-08', 'PB-10'))
    add('G', 'combo-week-dispersion-and-total',
        'Dispersion and total measure different properties over different windows.',
        COUNTS_AND_LOCATION, focus=(WEEK_STD, DAILY_SUM))
    add('H', 'boundary-unknown-category-with-daily-gap',
        'An unrecognized raw category supplies no evidence. The missing daily count still needs review.',
        (None, HOUR_COUNT, WEEK_COUNT, DISTANCE, HOUR), remove=('txn_count_24h',),
        untrusted='category', required=(('PB-06',),), forbidden=('PB-08', 'PB-10', 'PB-20'))
    return cases


def freeze(output):
    cases = build_cases()
    playbook = json.loads(KB_PATH.read_text(encoding='utf-8'))
    validate_references(cases, {chunk['rule_code'] for chunk in playbook['chunks']})
    for case in cases:
        project_evidence(case['context'])

    output.mkdir(parents=True, exist_ok=False)
    fixture = output / 'cases.json'
    data = (json.dumps(cases, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    fixture.write_bytes(data)
    manifest = {
        'version': VERSION,
        'seed': SEED,
        'case_count': len(cases),
        'extension_case_count': sum(case['reference_version'] == VERSION for case in cases),
        'scenario_count': len({case['scenario'] for case in cases}),
        'group_counts': {group: sum(group in case['groups'] for case in cases) for group in 'ABCDEFGH'},
        'fixture_sha256': hashlib.sha256(data).hexdigest(),
        'canonical_cases_sha256': hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(),
        'playbook_sha256': hashlib.sha256(KB_PATH.read_bytes()).hexdigest(),
        'retrieval_policy_sha256': hashlib.sha256((ROOT / 'llm_worker/retrieval_policy.py').read_bytes()).hexdigest(),
        'status': 'frozen-before-inference',
        'reference_status': 'TEAM_PROPOSED_PENDING_ANALYST',
    }
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    try:
        manifest = freeze(args.output_dir)
    except FileExistsError:
        parser.error('Refuse to overwrite a frozen holdout. Choose a new output directory.')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
