from dataclasses import dataclass
from datetime import date, datetime

from src.comparison import comparison_key
from src.models import AppConfig, CollectionResult, DailySnapshot, Offer, WatchRule
from src.telegram import is_sendable


@dataclass(frozen=True)
class RouteView:
    rule: WatchRule
    status: str
    offers: list[Offer]
    previous: DailySnapshot | None = None

    def budget(self) -> str:
        if self.status != 'ok' or not self.offers:
            return 'unknown'
        if self.rule.max_price is None:
            return 'unset'
        return 'within' if self.offers[0].price <= self.rule.max_price else 'above'


def build_board(result: CollectionResult, rules: list[WatchRule], previous: list[DailySnapshot],
                now: datetime) -> list[RouteView]:
    available = {o.key: o for o in result.offers if is_sendable(o, now)}
    prior = {s.rule_id: s for s in previous}
    rows = []
    for rule in rules:
        key = rule.rule_id
        offers = [available[k] for k in set(result.rule_offers.get(key, [])) if k in available]
        offers.sort(key=lambda o: (o.price, o.departure_date, o.return_date or o.departure_date, o.key))
        status = result.rule_status.get(key, 'error')
        if status == 'ok' and not offers:
            status = 'empty'
        rows.append(RouteView(rule, status, offers, prior.get(key)))
    return rows


def earlier_option(row: RouteView, today: date, config: AppConfig) -> Offer | None:
    if row.status != 'ok' or not row.offers:
        return None
    best = row.offers[0]
    ceiling = best.price * (100 + config.earlier_percent) / 100
    if row.rule.max_price is not None:
        ceiling = min(ceiling, row.rule.max_price)

    def comparable(o):
        if o.trip_type == 'one_way':
            return True
        a, b = comparison_key(best, today), comparison_key(o, today)
        return a and b and a.duration_bucket == b.duration_bucket

    candidates = (o for o in row.offers if o.price <= ceiling
                  and (o.departure_date - today).days >= config.preparation_days
                  and (best.departure_date - o.departure_date).days >= config.earlier_days
                  and comparable(o))
    return min(candidates, default=None, key=lambda o: (
        o.departure_date, o.price, o.stops if o.stops is not None else 999,
        o.return_stops if o.return_stops is not None else 999, o.key))

