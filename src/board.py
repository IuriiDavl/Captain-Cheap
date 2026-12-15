from dataclasses import dataclass
from datetime import datetime

from src.models import CollectionResult, DailySnapshot, Offer, WatchRule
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
