"""Score frozen playbook references independently of model generation."""
import argparse
import hashlib
import json
from pathlib import Path
from llm_worker.retrieval_policy import supports_weekly_count


def validate_references(cases, allowed):
    seen = set()
    for case in cases:
        if case['id'] in seen:
            raise ValueError('Duplicate reference case')
        seen.add(case['id'])
        groups = case.get('reference_groups')
        forbidden = case.get('forbidden_rules', [])
        if not isinstance(groups, list) or not groups:
            raise ValueError('Require reference groups')
        for group in groups:
            if not isinstance(group, list) or not group or any(not isinstance(x, str) for x in group):
                raise ValueError('Require nonempty rule alternatives')
            if len(group) != len(set(group)) or not set(group) <= allowed:
                raise ValueError('Invalid reference rule')
        if not isinstance(forbidden, list) or any(not isinstance(x, str) for x in forbidden):
            raise ValueError('Invalid forbidden rules')
        expected = {x for g in groups for x in g}
        if not set(forbidden) <= allowed or expected & set(forbidden):
            raise ValueError('Contradictory or unknown forbidden rule')
        if not case.get('reference_rationale') or not case.get('reference_version'):
            raise ValueError('Require rationale and reference version')


def score_case(case, sample):
    groups = case['reference_groups']
    retrieved = set(sample.get('retrieved_rules', []))
    selected = set(sample.get('checklist_rules', []))
    retrieval_hits = [bool(retrieved & set(g)) for g in groups]
    selection_hits = [bool(selected & set(g)) for g in groups]
    forbidden = sorted(selected & set(case.get('forbidden_rules', [])))
    inapplicable = []
    if 'PB-11' in selected and 'context' in case:
        count = (case['context'].get('features') or {}).get('trans_count_7d')
        if not supports_weekly_count(count):
            inapplicable.append('PB-11')
    valid = bool(sample['ok'])
    return {'case_id': case['id'], 'repeat': sample['repeat'], 'valid': valid,
            'provider': sample.get('provider'), 'groups': case.get('groups', []),
            'retrieval_covered': all(retrieval_hits),
            'group_coverage': sum(selection_hits) / len(groups) if valid else 0,
            'strict_pass': valid and all(selection_hits) and not forbidden and not inapplicable,
            'forbidden_selected': forbidden,
            'inapplicable_selected': inapplicable,
            'missing_groups': [g for g, hit in zip(groups, selection_hits) if not hit],
            'retrieved_rules': sorted(retrieved), 'selected_rules': sorted(selected),
            'failure_stage': sample.get('failure_stage')}


def summarize_scores(rows, planned):
    if not planned:
        raise ValueError('No planned measured cases')
    covered = [r for r in rows if r['retrieval_covered'] and r['valid']]
    valid = sum(r['valid'] for r in rows)
    strict = sum(r['strict_pass'] for r in rows)
    return {'planned': planned, 'attempted': len(rows), 'valid': valid, 'strict_passes': strict,
            'valid_rate': valid / planned,
            'retrieval_coverage_rate': sum(r['retrieval_covered'] for r in rows) / planned,
            'strict_success_rate': strict / planned,
            'mean_group_coverage': sum(r['group_coverage'] for r in rows) / planned,
            'selection_success_given_retrieved_and_valid':
                sum(r['strict_pass'] for r in covered) / len(covered) if covered else None,
            'forbidden_selection_count': sum(bool(r['forbidden_selected']) for r in rows),
            'inapplicable_selection_count': sum(bool(r['inapplicable_selected']) for r in rows)}


def evaluate(report, cases):
    expected_hash = hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()
    if report['cases_sha256'] != expected_hash:
        raise ValueError('References differ from the cases frozen for this run')
    lookup = {c['id']: c for c in cases}
    providers = report['config']['providers']
    repeats = report['config']['repeats']
    rows = []
    for sample in report['samples']:
        if sample['phase'] != 'measured':
            continue
        row = score_case(lookup[sample['case_id']], sample)
        if row['provider'] is None and len(providers) == 1:
            row['provider'] = providers[0]
        if row['provider'] not in providers:
            raise ValueError('Measured sample must identify a configured provider')
        rows.append(row)

    groups = sorted({group for case in cases for group in case.get('groups', [])})
    by_provider = {}
    for provider in providers:
        batch = [row for row in rows if row['provider'] == provider]
        by_provider[provider] = summarize_scores(batch, len(cases) * repeats)
        by_provider[provider]['by_group'] = {
            group: summarize_scores([row for row in batch if group in row['groups']],
                                    repeats * sum(group in case.get('groups', []) for case in cases))
            for group in groups
        }
    return {'mode': report['mode'], **summarize_scores(rows, len(cases) * repeats * len(providers)),
            'by_provider': by_provider, 'cases_sha256': expected_hash, 'samples': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--cases', type=Path, default=Path(__file__).parent / 'fixtures/playbook_v2_cases.json')
    args = parser.parse_args()
    from llm_worker.local_integration import KB_PATH
    cases = json.loads(args.cases.read_text(encoding='utf-8'))
    kb = json.loads(KB_PATH.read_text(encoding='utf-8'))
    validate_references(cases, {c['rule_code'] for c in kb['chunks']})
    report = json.loads(args.report.read_text(encoding='utf-8'))
    result = evaluate(report, cases)
    output = args.report.parent
    (output/'quality.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    lines = ['# Playbook checklist evaluation', '',
             'References authored before inference; team proposals, not independently adjudicated ground truth.',
             'Strict pass requires every reference group, no forbidden or inapplicable rule, and a valid brief.',
             'Denominator includes all planned measured calls; warm-ups excluded.', '']
    for key, value in result.items():
        if key not in ('samples', 'by_provider'):
            lines.append(f'- {key}: {value}')
    lines += ['', '| Provider | Case group | Attempted / planned | Valid / planned | Strict / planned | Retrieval coverage |',
              '|---|---|---:|---:|---:|---:|']
    for provider, totals in result['by_provider'].items():
        for group, stats in [('All', totals), *totals['by_group'].items()]:
            planned = stats['planned']
            lines.append(f"| {provider} | {group} | {stats['attempted']}/{planned} | {stats['valid']}/{planned} "
                         f"| {stats['strict_passes']}/{planned} | {stats['retrieval_coverage_rate']:.1%} |")
    lines += ['', '| Provider | Case | Repeat | Valid | Retrieval covers groups | Strict pass | Selected | Missing groups | Forbidden | Inapplicable |',
              '|---|---|---:|---|---|---|---|---|---|---|']
    for row in result['samples']:
        lines.append('| ' + ' | '.join(str(row[k]) for k in
            ('provider','case_id','repeat','valid','retrieval_covered','strict_pass','selected_rules','missing_groups','forbidden_selected','inapplicable_selected')) + ' |')
    (output/'quality.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('samples', 'by_provider')}, indent=2))


if __name__ == '__main__':
    main()
