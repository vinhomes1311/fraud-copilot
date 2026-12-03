"""Derive analyst-facing interpretations and checks from projected case evidence."""

from fraud_common.schemas import AnalystInsight

from .brief_renderer import case_facts


AMOUNT = 'EV-AMOUNT'
WEEKLY_MEAN = 'EV-FEATURE-avg_amt_7d'
WEEKLY_MAX = 'EV-FEATURE-max_amt_7d'
WEEKLY_COUNT = 'EV-FEATURE-trans_count_7d'
DAILY_MEAN = 'EV-FEATURE-avg_amt_24h'
DAILY_COUNT = 'EV-FEATURE-txn_count_24h'
HOURLY_COUNT = 'EV-FEATURE-trans_count_1h'
WEEKLY_MAX_GAP = 'EV-MAX-7D-GAP'
AMOUNT_HISTORY_GAPS = ('EV-HISTORY-GAP', 'EV-BASELINE-GAP', 'EV-HISTORY-7D-GAP', 'EV-BASELINE-7D-GAP')
AMOUNT_FACTORS = {'amt', 'amt_vs_avg_ratio', 'amt_to_avg_7d_ratio', 'amt_to_max_7d_ratio'}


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
            next_check=next_check, evidence=case_facts({key: evidence[key] for key in references}, include_gaps=True),
        )

    amount, mean, maximum, daily_mean = (value(key) for key in (AMOUNT, WEEKLY_MEAN, WEEKLY_MAX, DAILY_MEAN))
    week, day, hour = (count(key) for key in (WEEKLY_COUNT, DAILY_COUNT, HOURLY_COUNT))
    weekly_mean_valid = bool(week and mean is not None and mean > 0)
    weekly_max_valid = bool(week and maximum is not None and maximum > 0)
    if weekly_mean_valid and weekly_max_valid and (mean > maximum or (week == 1 and mean != maximum)):
        weekly_mean_valid = weekly_max_valid = False
    daily_mean_valid = bool(day and daily_mean is not None and daily_mean > 0)
    valid_daily_window = day is not None and (week is None or day <= week) and (hour is None or hour <= day)

    if WEEKLY_MAX_GAP in evidence:
        add('weekly_maximum_gap', 'Weekly maximum needs verification',
            'A comparison with the maximum from the previous 7 days depends on verifying that reference amount.',
            'Until then, an apparent exceedance carries little weight in the amount review.',
            'If that comparison matters, reconstruct the maximum from the prior transactions in that window before assessing the current amount.',
            [key for key in (WEEKLY_MAX_GAP, AMOUNT, WEEKLY_COUNT) if key in evidence])

    if amount is not None and weekly_mean_valid and weekly_max_valid and amount > mean:
        relation = 'below' if amount < maximum else 'equal to' if amount == maximum else 'above'
        references = [AMOUNT, WEEKLY_MEAN, WEEKLY_MAX, WEEKLY_COUNT]
        if week == 1:
            relevance = 'The weekly comparison reflects a single prior purchase, so it offers limited evidence about usual spending.'
        elif amount > maximum:
            relevance = 'The amount exceeds every recorded purchase in that window, giving you a specific amount exception to verify.'
        else:
            relevance = 'Knowing that the prior window includes a purchase at least as large narrows the amount-only concern.'
        next_check = ('If the amount warrants follow-up, compare the merchant and category with those of the '
                      'highest-amount prior purchase in that window.')
        if day == 1 and week > 1 and valid_daily_window:
            references.append(DAILY_COUNT)
            next_check = ('If the amount warrants follow-up, compare the merchant and category with the single '
                          'transaction in the preceding 24 hours and with the purchase that set the weekly maximum.')
        if daily_mean_valid and valid_daily_window and day < week and amount <= daily_mean <= maximum:
            references.extend(key for key in (DAILY_MEAN, DAILY_COUNT) if key not in references)
            relevance = ('The amount is at or below the average from the previous 24 hours, so the amount concern '
                         'changes with the comparison window.')
        add('weekly_amount_comparison', 'Amount compared with recent spending',
            'The amount is above the average from the previous 7 days and '
            f'{relation} the recorded maximum for that window.',
            relevance, next_check, references)
    elif amount is not None and weekly_max_valid and amount > maximum:
        add('above_weekly_maximum', 'Amount above the weekly maximum',
            'The transaction amount exceeds the largest purchase recorded in the previous 7 days.',
            'This defines an amount exception within the observed window, whose transaction count gives the comparison context.',
            'If the exception warrants follow-up, compare the merchant and category with the prior maximum and check earlier records for comparable purchases.',
            (AMOUNT, WEEKLY_MAX, WEEKLY_COUNT))
    elif amount is not None and daily_mean_valid and amount > daily_mean:
        relevance = ('The daily comparison rests on one prior purchase, so it offers a specific comparison point.'
                     if day == 1 else 'The individual purchases behind the mean can show whether similar amounts recur in that window.')
        add('daily_amount_comparison', 'Amount compared with the preceding day',
            'The transaction amount is above the average for the previous 24 hours.',
            relevance, 'If this difference affects review priority, inspect the prior amounts and merchant details for a comparable purchase.',
            (AMOUNT, DAILY_MEAN, DAILY_COUNT))
    elif amount is not None and weekly_mean_valid and amount > mean:
        add('above_weekly_mean', 'Amount above the weekly average',
            'The transaction amount is above the average for the previous 7 days.',
            'The mean supplies a point of comparison. The individual amounts are needed to determine whether this purchase exceeds the observed range.',
            'If the amount warrants follow-up, inspect the weekly transactions for the maximum and purchases in a comparable merchant category.',
            (AMOUNT, WEEKLY_MEAN, WEEKLY_COUNT))

    if valid_daily_window and hour is not None and 2 <= hour and 2 * hour > day:
        add('activity_concentration', 'Activity concentrated in the preceding hour',
            'Most of the transactions recorded in the previous 24 hours occurred in the preceding hour.',
            'This narrows the records to check for a sequence of related attempts.',
            'If the timing affects the review, compare timestamps, merchant references, and authorization outcomes to distinguish retries from separate purchases.',
            (HOURLY_COUNT, DAILY_COUNT))
    elif valid_daily_window and week and day >= 2 and 2 * day > week:
        add('activity_concentrated_in_day', 'Weekly activity concentrated in the preceding day',
            'Most transactions recorded in the previous 7 days occurred in the preceding 24 hours.',
            'Comparable earlier periods help determine how much weight to give this concentration of recorded activity.',
            'If the concentration warrants a closer look, compare merchant references and transaction times with an earlier active day.',
            (DAILY_COUNT, WEEKLY_COUNT))

    amount_factors = {}
    for key, item in evidence.items():
        if (key.startswith('EV-FACTOR-') and item['feature'] in AMOUNT_FACTORS
                and item['contribution'] > 0):
            amount_factors.setdefault(item['feature'], key)
    if len(amount_factors) >= 2:
        add('shared_amount_signal', 'Several model factors share the purchase amount',
            'Multiple factors that increased the model output use the same purchase amount, either directly or in a historical ratio.',
            'The shared input supports one amount-related line of inquiry.',
            'If the amount drives the review, verify the history ratios and check the authorization details for independent evidence.',
            list(amount_factors.values()))

    if valid_daily_window and week and day == 0:
        add('activity_outside_daily_window', 'Weekly activity outside the preceding day',
            'The weekly transactions were recorded before the preceding 24 hours.',
            'The older weekly records provide a comparison window for this purchase.',
            'If you need a spending comparison, retrieve the weekly records and check their timestamps, merchant categories, and amounts against the purchase under review.',
            (WEEKLY_COUNT, DAILY_COUNT))
    elif (amount is not None and WEEKLY_MAX_GAP not in evidence and (week is not None or day is not None)
          and not (weekly_mean_valid or weekly_max_valid or daily_mean_valid)
          and any(key in evidence for key in AMOUNT_HISTORY_GAPS)):
        references = [key for key in (*AMOUNT_HISTORY_GAPS, WEEKLY_COUNT, DAILY_COUNT) if key in evidence]
        add('limited_amount_history', 'Limited basis for judging the amount',
            'An amount comparison for this purchase depends on establishing a usable baseline from earlier transactions.',
            'Authorization details can inform the review while the spending comparison remains unresolved.',
            'If a historical comparison would help, verify the dates, counts, and amounts of prior purchases before choosing a baseline.',
            references)

    return candidates


def brief_insights(evidence, preferred=None):
    insights = available_insights(evidence)
    if preferred is not None:
        insights.pop(preferred.id, None)
        return [preferred, *list(insights.values())[:2]]
    return list(insights.values())[:3]
