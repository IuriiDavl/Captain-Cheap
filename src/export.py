"""Allowlisted public snapshot. The database and raw API responses stay outside Pages."""
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from src.board import RouteView, earlier_option
from src.config import local_today
from src.models import AppConfig


def public_url(url):
    try:
        parts = urlsplit(url or '')
        if parts.scheme == 'https' and parts.netloc in ('aviasales.ru', 'www.aviasales.ru'):
            return url
    except ValueError:
        pass
    return None


def price_point(day, o):
    return {'day': day.isoformat(), 'priceKop': int(o.price * 100),
            'departure': o.departure_date.isoformat(), 'returnDate': o.return_date and o.return_date.isoformat()}


def export_board(rows: list[RouteView], generated_at: datetime, output: Path, *,
                 config=AppConfig(), signals=(), db=None) -> None:
    if rows and all(row.status == 'error' for row in rows):
        return
    today = local_today(generated_at, config.timezone)
    discounts = {s.offer.key: float(s.discount_percent) for s in signals if 'discount' in s.reasons
                 and s.discount_percent is not None and s.observation_days >= max(config.min_history_days,
                                                                                 config.min_history_observations)}
    routes = []
    for row in rows:
        rule = row.rule
        early = earlier_option(row, today, config)
        offers = []
        for o in row.offers if row.status != 'error' else []:
            offers.append(dict(price_point(today, o), id=o.key, stops=o.stops, returnStops=o.return_stops,
                               observedAt=o.observed_at.isoformat(), bookingUrl=public_url(o.booking_url),
                               earlier=o == early, discountPercent=discounts.get(o.key)))
        history = db.history(rule.rule_id, today, 90) if db else []
        prev = row.previous
        routes.append(dict(id=rule.rule_id, origin=rule.origin, destination=rule.destination,
                           name=rule.name, region=rule.region, priority=rule.priority,
                           tripType=rule.trip_type, status=row.status,
                           budgetKop=int(rule.max_price * 100) if rule.max_price else None,
                           history=[price_point(s.day, s.offer) for s in history],
                           offers=offers, previous=price_point(prev.day, prev.offer) if prev and prev.offer else None))
    payload = dict(schemaVersion=1, generatedAt=generated_at.isoformat(), routes=routes)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + '.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    temporary.replace(output)
