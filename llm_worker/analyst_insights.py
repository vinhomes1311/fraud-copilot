"""Derive analyst-facing interpretations and checks from projected case evidence."""

from math import isfinite

from fraud_common.schemas import AnalystInsight

from .brief_renderer import case_facts, display_number


AMOUNT = 'EV-AMOUNT'
WEEKLY_MEAN = 'EV-FEATURE-avg_amt_7d'
WEEKLY_MAX = 'EV-FEATURE-max_amt_7d'
WEEKLY_COUNT = 'EV-FEATURE-trans_count_7d'
DAILY_MEAN = 'EV-FEATURE-avg_amt_24h'
DAILY_COUNT = 'EV-FEATURE-txn_count_24h'
HOURLY_COUNT = 'EV-FEATURE-trans_count_1h'
AMOUNT_FACTORS = {'amt', 'amt_vs_avg_ratio', 'amt_to_avg_7d_ratio', 'amt_to_max_7d_ratio'}


def _multiple(amount, reference):
    ratio = amount / reference
    return f' (about {ratio:.2f}×)' if isfinite(ratio) and round(ratio, 2) > 1 else ''


def available_insights(evidence: dict) -> dict[str, AnalystInsight]:
    """Return applicable deductions in review order, with links to supporting facts."""
    candidates = {}

    def value(key):
        return evidence.get(key, {}).get('value')

    def count(key):
        raw = value(key)
        return int(raw) if raw is not None and raw >= 0 and raw == int(raw) else None

    def add(insight_id, title, deduction, decision_relevance, next_check, references):
        candidates[insight_id] = AnalystInsight(
            id=insight_id, title=title, deduction=deduction, decision_relevance=decision_relevance,
            next_check=next_check, evidence=case_facts({key: evidence[key] for key in references}),
        )

    amount, mean, maximum, daily_mean = (value(key) for key in (AMOUNT, WEEKLY_MEAN, WEEKLY_MAX, DAILY_MEAN))
    week, day, hour = (count(key) for key in (WEEKLY_COUNT, DAILY_COUNT, HOURLY_COUNT))
    weekly_mean_valid = bool(week and mean is not None and mean > 0)
    weekly_max_valid = bool(week and maximum is not None and maximum > 0)
    if weekly_mean_valid and weekly_max_valid and (mean > maximum or (week == 1 and mean != maximum)):
        weekly_mean_valid = weekly_max_valid = False
    daily_mean_valid = bool(day and daily_mean is not None and daily_mean > 0)
    valid_daily_window = day is not None and (week is None or day <= week) and (hour is None or hour <= day)

    if 'EV-MAX-7D-GAP' in evidence:
        add('weekly_maximum_gap', 'Weekly maximum needs verification',
            'The weekly maximum comparison lacks a valid reference amount.',
            'Treat any apparent exceedance of the weekly maximum as unresolved until the prior maximum is verified.',
            'Reconstruct the maximum from the transactions preceding this purchase in the 7-day window.',
            [key for key in (AMOUNT, WEEKLY_COUNT) if key in evidence])

    if amount is not None and weekly_mean_valid and weekly_max_valid and amount > mean:
        relation = 'below' if amount < maximum else 'equal to' if amount == maximum else 'above'
        references = [AMOUNT, WEEKLY_MEAN, WEEKLY_MAX, WEEKLY_COUNT]
        if week == 1:
            relevance = 'The weekly comparison reflects a single prior purchase, so it offers limited evidence about usual spending.'
        elif amount > maximum:
            relevance = 'The amount exceeds every recorded purchase in that window, giving you a specific amount exception to verify.'
        else:
            relevance = 'The purchase is larger than the weekly average. The recorded maximum shows that the card has seen an amount at least this large.'
        next_check = ('Compare merchant, category, and authorization details with the highest-amount prior purchase. '
                      'A comparable purchase weakens the amount-only concern.')
        if day == 1 and week > 1 and valid_daily_window:
            references.append(DAILY_COUNT)
            next_check = ('Compare merchant, category, and authorization details with the single transaction in the preceding '
                          '24 hours and with the weekly maximum transaction. A comparable purchase weakens the amount-only concern.')
        if daily_mean_valid and valid_daily_window and day < week and amount <= daily_mean <= maximum:
            references.extend(key for key in (DAILY_MEAN, DAILY_COUNT) if key not in references)
            relevance = (f'The amount is at or below the preceding 24-hour average of {display_number(daily_mean)}, '
                         'so the amount concern changes with the comparison window. Inspect which recent purchases '
                         'account for the higher daily average.')
        add('weekly_amount_comparison', 'Amount compared with recent spending',
            f'The amount of {display_number(amount)} was above the prior 7-day average of {display_number(mean)}'
            f'{_multiple(amount, mean)} and {relation} the recorded 7-day maximum of {display_number(maximum)}.',
            relevance, next_check, references)
    elif amount is not None and weekly_max_valid and amount > maximum:
        add('above_weekly_maximum', 'Amount above the weekly maximum',
            f'The amount of {display_number(amount)} exceeds the largest of the {week} recorded prior 7-day purchases '
            f'({display_number(maximum)}).',
            'This is an exception within the observed week. The size of that history determines how much weight to give it.',
            'Compare the merchant, category, and authorization details with the prior maximum and check earlier history for comparable purchases.',
            (AMOUNT, WEEKLY_MAX, WEEKLY_COUNT))
    elif amount is not None and daily_mean_valid and amount > daily_mean:
        relevance = ('The daily comparison rests on one prior purchase, so use it as a specific comparison point.'
                     if day == 1 else 'The amount is elevated against the daily mean. Individual purchases can show whether similar amounts recur.')
        add('daily_amount_comparison', 'Amount compared with the preceding day',
            f'The amount of {display_number(amount)} exceeds the prior 24-hour average of {display_number(daily_mean)}'
            f'{_multiple(amount, daily_mean)} across {day} recorded transaction{"s" if day != 1 else ""}.',
            relevance, 'Inspect the individual prior amounts and merchant details for a comparable purchase.',
            (AMOUNT, DAILY_MEAN, DAILY_COUNT))
    elif amount is not None and weekly_mean_valid and amount > mean:
        add('above_weekly_mean', 'Amount above the weekly average',
            f'The amount of {display_number(amount)} exceeds the prior 7-day average of {display_number(mean)}'
            f'{_multiple(amount, mean)}.',
            'The mean supplies a point of comparison. The individual amounts are needed to determine whether this purchase exceeds the observed range.',
            'Inspect the weekly amounts to verify the largest purchase and look for comparable merchants and categories.',
            (AMOUNT, WEEKLY_MEAN, WEEKLY_COUNT))

    if valid_daily_window and hour is not None and 2 <= hour and 2 * hour > day:
        add('activity_concentration', 'Activity concentrated in the preceding hour',
            f'{hour} of the {day} transactions recorded in the preceding 24 hours occurred in the last hour.',
            'The concentration gives you a short sequence to review. Repeated attempts at one purchase and distinct purchases would carry different weight.',
            'Compare timestamps, merchant references, and any available authorization outcomes to distinguish retries from separate purchases.',
            (HOURLY_COUNT, DAILY_COUNT))
    elif valid_daily_window and week and day >= 2 and 2 * day > week:
        add('activity_concentrated_in_day', 'Weekly activity concentrated in the preceding day',
            f'{day} of the {week} transactions recorded in the preceding 7 days occurred in the last 24 hours.',
            'Most of the observed activity is recent. Comparable earlier periods are needed to judge whether the concentration is unusual for the card.',
            'Inspect the daily sequence for related merchant references, then compare it with earlier active days if available.',
            (DAILY_COUNT, WEEKLY_COUNT))

    amount_factors = {}
    for key, item in evidence.items():
        if (key.startswith('EV-FACTOR-') and item['feature'] in AMOUNT_FACTORS
                and item['contribution'] > 0):
            amount_factors.setdefault(item['feature'], key)
    if len(amount_factors) >= 2:
        add('shared_amount_signal', 'Several model factors share the purchase amount',
            'Multiple factors that increased the model output use the same purchase amount, either directly or in a historical ratio.',
            'These factors support one amount-related line of inquiry. An independent signal would add more weight than another amount ratio.',
            'Verify the historical comparisons, then look for separate support in the authorization details or transaction sequence.',
            list(amount_factors.values()))

    if valid_daily_window and week and day == 0:
        add('activity_outside_daily_window', 'Weekly activity outside the preceding day',
            f'The preceding 24 hours recorded no transactions. The weekly count of {week} comes from earlier in the week.',
            'Use the older weekly transactions for context. The daily window offers no spending comparison for this purchase.',
            'Compare the purchase with timestamped weekly records and verify their relevance to the current merchant and category.',
            (WEEKLY_COUNT, DAILY_COUNT))
    elif (amount is not None and 'EV-MAX-7D-GAP' not in evidence and (week is not None or day is not None)
          and not (weekly_mean_valid or weekly_max_valid or daily_mean_valid)):
        references = [key for key in (WEEKLY_COUNT, DAILY_COUNT) if key in evidence]
        add('limited_amount_history', 'Limited basis for judging the amount',
            'The supplied history provides no usable amount baseline for this purchase.',
            'Leave the amount-versus-history question open. Authorization details or additional comparable purchases can inform the decision.',
            'Retrieve prior transaction records and verify their counts and amounts before using a spending comparison.',
            references)

    return candidates


def brief_insights(evidence, preferred=None):
    insights = available_insights(evidence)
    if preferred is not None:
        insights.pop(preferred.id, None)
        return [preferred, *list(insights.values())[:2]]
    return list(insights.values())[:3]
