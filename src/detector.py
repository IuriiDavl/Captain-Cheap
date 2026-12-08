from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from statistics import median

from src.collector import matches_rule
from src.comparison import comparison_key
from src.config import local_today
from src.models import AppConfig, DailyMinimum, Offer, Signal, WatchRule


def detect(offer: Offer, rules: list[WatchRule], history: list[DailyMinimum], config: AppConfig) -> Signal | None:
    today = local_today(offer.observed_at, config.timezone)
    matched = [rule for rule in rules if matches_rule(offer, rule, today)]
    if not matched:
        return None
    reasons = set()
    if offer.is_special:
        reasons.add('special')
    if any(rule.max_price is not None and offer.price <= rule.max_price for rule in matched):
        reasons.add('target')
    baseline = None
    discount = None
    if comparison_key(offer, today) is not None:
        days = {}
        for sample in history:
            if today-timedelta(days=config.history_window_days) <= sample.day < today and sample.price > 0:
                days[sample.day] = min(sample.price, days.get(sample.day, sample.price))
        if len(days) >= max(config.min_history_observations, config.min_history_days):
            baseline = Decimal(median(days.values()))
            discount = (baseline-offer.price)/baseline*100
            if offer.price*100 <= baseline*(100-config.discount_percent):
                reasons.add('discount')
            if offer.price < min(days.values()):
                reasons.add('historical_low')
    return Signal(offer, reasons, baseline, discount) if reasons else None


def select_signals(signals: list[Signal]) -> list[Signal]:
    """Keep two cheapest hot signals per route/type before delivery deduplication.

    Target alerts are independent: removing a hot reason must not suppress them.
    Collection has already merged observations with the same stable offer key.
    """
    hot_reasons = {'special', 'discount', 'historical_low'}
    counts = {}
    selected = []
    for signal in sorted(signals, key=lambda s: (s.offer.price, s.offer.departure_date,
                                                s.offer.return_date or s.offer.departure_date, s.offer.key)):
        o = signal.offer
        group = (o.origin, o.destination, o.trip_type)
        reasons = set(signal.reasons)
        if reasons & hot_reasons:
            count = counts.get(group, 0)
            counts[group] = count + 1
            if count >= 2:
                reasons -= hot_reasons
        if reasons:
            selected.append(Signal(o, reasons, signal.median, signal.discount_percent))
    return selected
