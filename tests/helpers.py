from datetime import date, datetime, timezone
from decimal import Decimal

import requests

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)


def offer(**changes):
    from src.models import Offer
    values = dict(key='fare', origin='OVB', destination='BKK', departure_date=date(2026, 12, 10),
                  return_date=None, trip_type='one_way', price=Decimal('10000'), currency='rub',
                  stops=1, return_stops=None, airline='S7', booking_url='https://www.aviasales.ru/search/example',
                  source='aviasales', is_special=False, observed_at=NOW)
    values.update(changes)
    return Offer(**values)


def raw_offer(**changes):
    values = dict(origin='OVB', destination='BKK', price=10000, airline='S7', flight_number='123',
                  departure_at='2026-12-10T12:00:00+07:00', transfers=1,
                  link='/search/OVB1012BKK1')
    values.update(changes)
    return values


def response(status=200, payload=None, headers=None):
    r = requests.Response()
    r.status_code = status
    import json
    r._content = json.dumps({'success': True, 'currency': 'rub', 'data': []} if payload is None else payload).encode()
    r.headers.update(headers or {})
    return r


class Session:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        value = next(self.responses)
        if isinstance(value, Exception):
            raise value
        return value
