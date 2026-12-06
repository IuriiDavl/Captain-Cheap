from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urljoin, urlsplit

from src.http import SafeHTTP
from src.models import ApiCapabilities, Offer, QueryResult, SearchQuery, stable_key

BASE = 'https://api.travelpayouts.com/aviasales/v3/'


def timestamp(value) -> datetime | None:
    if not value:
        return None
    result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Timestamp must include timezone')
    return result


def safe_link(value) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    url = urljoin('https://www.aviasales.ru', value)
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.hostname not in {'www.aviasales.ru', 'aviasales.ru', 'www.aviasales.com', 'aviasales.com'}:
        return None
    if parsed.username or parsed.password or any(ord(c) < 32 for c in value):
        return None
    forbidden = {'token', 'access_token', 'api_key', 'apikey', 'chat_id'}
    if forbidden.intersection(k.lower() for k in parse_qs(parsed.query)):
        return None
    return url


def normalize_offer(raw: dict, query: SearchQuery, now: datetime, currency: str = 'rub') -> Offer | None:
    try:
        if raw.get('origin') != query.origin or not re.fullmatch('[A-Z]{3}', str(raw.get('destination', ''))):
            return None
        if query.destination and raw['destination'] != query.destination:
            return None
        if currency != 'rub' or raw.get('currency', currency) != 'rub' or isinstance(raw.get('price'), bool):
            return None
        price = Decimal(str(raw['price']))
        if not price.is_finite() or price <= 0 or price > Decimal(2**63-1)/100 or price != price.quantize(Decimal('.01')):
            return None
        departure = timestamp(raw['departure_at'])
        returning = timestamp(raw.get('return_at'))
        if departure is None or (returning and returning < departure):
            return None
        trip_type = 'round_trip' if returning else 'one_way'
        if query.trip_type is not None and trip_type != query.trip_type:
            return None
        stops = raw.get('transfers')
        return_stops = raw.get('return_transfers') if returning else None
        if any(v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0) for v in (stops, return_stops)):
            return None
        airline = str(raw['airline']) if raw.get('airline') else None
        flight = str(raw['flight_number']) if raw.get('flight_number') is not None else None
        if airline and not re.fullmatch('[A-Z0-9]{2,3}', airline):
            airline = None
        if flight and not re.fullmatch('[A-Z0-9 -]{1,15}', flight):
            flight = None
        key = stable_key(('aviasales', query.origin, raw['destination'],
                          departure.astimezone(timezone.utc).isoformat(),
                          returning.astimezone(timezone.utc).isoformat() if returning else None,
                          trip_type, airline, flight, stops, return_stops))
        return Offer(
            key=key, origin=query.origin, destination=raw['destination'], departure_date=departure.date(),
            return_date=returning.date() if returning else None, trip_type=trip_type,
            price=price, currency='rub', stops=stops, return_stops=return_stops,
            airline=airline, booking_url=safe_link(raw.get('link')), source='aviasales',
            is_special=query.kind == 'specials', observed_at=now.astimezone(timezone.utc),
            source_updated_at=timestamp(raw.get('found_at') or raw.get('updated_at')),
            expires_at=timestamp(raw.get('expires_at')), departure_at=departure, return_at=returning,
            flight_number=flight,
        )
    except (ValueError, TypeError, KeyError, InvalidOperation, OverflowError):
        return None


class AviasalesClient:
    def __init__(self, session, token: str, capabilities: ApiCapabilities | None = None,
                 *, page_size=1000, max_pages=10, clock=None, **http_options):
        if not token:
            raise ValueError('AVIASALES_TOKEN is missing')
        self.capabilities = capabilities or ApiCapabilities()
        self.http = SafeHTTP(session, **http_options)
        self._token = token
        self.page_size = page_size
        self.max_pages = max_pages
        self.clock = clock

    @property
    def requests_count(self) -> int:
        return self.http.requests_count

    def fetch(self, query: SearchQuery, now: datetime) -> QueryResult:
        result = QueryResult(query)
        before = self.requests_count
        endpoint = 'get_special_offers' if query.kind == 'specials' else 'prices_for_dates'
        periods = []
        if query.kind == 'specials':
            if not self.capabilities.supports_specials:
                return QueryResult(query, status='error', errors=['specials_unavailable'])
            periods = [None]
        elif query.end_exclusive <= query.start:
            return QueryResult(query, status='error', errors=['invalid_date_window'])
        elif query.end_exclusive - query.start == timedelta(days=1):
            periods = [query.start.isoformat()]
        else:
            month = query.start.replace(day=1)
            while month < query.end_exclusive:
                periods.append(month.strftime('%Y-%m'))
                month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        seen = {}
        completed_pages = 0
        failed = False
        for period in periods:
            for page in range(1, self.max_pages + 1):
                params = {'origin': query.origin, 'currency': 'rub', 'market': 'ru'}
                if query.destination:
                    params['destination'] = query.destination
                if query.kind == 'specials':
                    params['locale'] = 'ru'
                else:
                    params.update(departure_at=period, one_way=str(query.trip_type == 'one_way').lower(),
                                  unique=str(query.unique).lower(), sorting='price', direct=str(query.direct).lower(),
                                  limit=self.page_size, page=page)
                http = self.http.request('GET', BASE + endpoint, params=params,
                                         headers={'X-Access-Token': self._token, 'Accept-Encoding': 'gzip, deflate'})
                payload = http.payload
                if http.error:
                    result.errors.append(http.error)
                    failed = True
                    break
                if payload.get('success') is False or payload.get('currency') != 'rub' or not isinstance(payload.get('data'), list):
                    result.errors.append('invalid_api_response')
                    failed = True
                    break
                completed_pages += 1
                observed_at = self.clock() if self.clock is not None else now
                for raw in payload['data']:
                    offer = normalize_offer(raw, query, observed_at, payload['currency']) if isinstance(raw, dict) else None
                    if offer is None:
                        result.errors.append('invalid_offer')
                        continue
                    if not query.start <= offer.departure_date < query.end_exclusive:
                        continue
                    if offer.expires_at and offer.expires_at <= observed_at:
                        continue
                    if offer.departure_at and offer.departure_at <= observed_at:
                        continue
                    # Do not let a reflected credential reach the public database via a link.
                    if offer.booking_url and self._token in offer.booking_url:
                        from dataclasses import replace
                        offer = replace(offer, booking_url=None)
                    prior = seen.get(offer.key)
                    if prior is None or offer.price < prior.price:
                        seen[offer.key] = offer
                if query.kind == 'specials' or len(payload['data']) < self.page_size:
                    break
                if page == self.max_pages:
                    result.errors.append('pagination_truncated')
                    failed = True
            if failed:
                break
        result.offers = list(seen.values())
        result.requests_count = self.requests_count - before
        result.errors = list(dict.fromkeys(result.errors))
        if result.errors:
            result.status = 'partial' if completed_pages else 'error'
        return result
