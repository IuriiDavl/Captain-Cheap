from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta

from src.config import local_today
from src.models import AppConfig, CollectionResult, Offer, SearchQuery, WatchRule


def watch_query(rule: WatchRule, today: date) -> SearchQuery:
    return SearchQuery(rule.origin, rule.destination, rule.trip_type, today,
                       today + timedelta(days=rule.days_ahead), direct=rule.max_stops == 0)


def build_queries(config: AppConfig, rules: list[WatchRule], today: date) -> list[SearchQuery]:
    queries = []
    if config.hot_enabled:
        for origin in config.origins:
            queries.append(SearchQuery(origin, None, None, today, today + timedelta(days=config.hot_days), 'specials'))
            for trip_type in ('one_way', 'round_trip'):
                for day in range(config.hot_days):
                    start = today + timedelta(days=day)
                    queries.append(SearchQuery(origin, None, trip_type, start, start + timedelta(days=1), unique=True))
    queries.extend(watch_query(rule, today) for rule in rules)
    return list(dict.fromkeys(queries))


def matches_rule(offer: Offer, rule: WatchRule, today: date) -> bool:
    if (offer.origin, offer.destination, offer.trip_type) != (rule.origin, rule.destination, rule.trip_type):
        return False
    if not today <= offer.departure_date < today + timedelta(days=rule.days_ahead):
        return False
    if rule.max_stops is not None:
        if offer.stops is None or offer.stops > rule.max_stops:
            return False
        if offer.trip_type == 'round_trip' and (offer.return_stops is None or offer.return_stops > rule.max_stops):
            return False
    return True


def collect(client, queries: list[SearchQuery], rules: list[WatchRule], now: datetime) -> CollectionResult:
    today = local_today(now, 'Asia/Novosibirsk')
    results = []
    unique = {}
    for query in queries:
        result = client.fetch(query, now)
        results.append(result)
        for offer in result.offers:
            if not query.start <= offer.departure_date < query.end_exclusive:
                continue
            previous = unique.get(offer.key)
            if previous is None:
                unique[offer.key] = offer
            else:
                richer = offer if offer.stops is not None else previous
                cheapest = min((previous, offer), key=lambda o: o.price)
                unique[offer.key] = replace(richer, price=cheapest.price,
                    booking_url=cheapest.booking_url or richer.booking_url,
                    is_special=previous.is_special or offer.is_special,
                    observed_at=max(previous.observed_at, offer.observed_at))
    by_query = {result.query: result.status for result in results}
    return CollectionResult(results, list(unique.values()),
        {r.rule_id: [o.key for o in unique.values() if matches_rule(o, r, today)] for r in rules},
        {r.rule_id: by_query.get(watch_query(r, today), 'error') for r in rules})
