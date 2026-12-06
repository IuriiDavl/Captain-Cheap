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
    hot = config.hot_enabled and offer.origin in config.origins and today <= offer.departure_date < today + timedelta(days=config.hot_days)
    if not hot and not matched:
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
