from datetime import date

import pytest
import requests

from tests.helpers import NOW, Session, raw_offer, response


def query(**changes):
    from src.models import SearchQuery
    values = dict(origin='OVB', destination='BKK', trip_type='one_way',
                  start=date(2026, 12, 6), end_exclusive=date(2027, 1, 5))
    values.update(changes)
    return SearchQuery(**values)


def client(session, **kwargs):
    from src.aviasales import AviasalesClient
    return AviasalesClient(session, 'test-private-token', sleep=lambda _: None, interval=0, **kwargs)


def test_paginates_without_losing_offers():
    session = Session(response(payload={'success': True, 'currency': 'rub', 'data': [raw_offer()]}),
                      response(), response())
    result = client(session, page_size=1).fetch(query(), NOW)
    assert result.status == 'ok'
    assert len(result.offers) == 1
    assert result.requests_count == 3
    assert session.calls[1][2]['params']['page'] == 2
    assert session.calls[2][2]['params']['departure_at'] == '2027-01'


def test_partial_page_failure_is_not_empty_success():
    session = Session(response(payload={'success': True, 'currency': 'rub', 'data': [raw_offer()]}), response(400))
    result = client(session, page_size=1).fetch(query(), NOW)
    assert result.status == 'partial'
    assert len(result.offers) == 1


@pytest.mark.parametrize('changes', [dict(price=0), dict(price='nan'), dict(price=-1), dict(currency='usd'),
                                   dict(origin='BAX'), dict(destination='IST'), dict(departure_at='bad'),
                                   dict(return_at='2026-12-01T10:00:00+07:00')])
def test_rejects_nonpositive_price_wrong_currency_and_route(changes):
    from src.aviasales import normalize_offer
    assert normalize_offer(raw_offer(**changes), query(), NOW) is None


def test_missing_stops_remain_unknown():
    from src.aviasales import normalize_offer
    row = raw_offer()
    del row['transfers']
    assert normalize_offer(row, query(), NOW).stops is None


def test_round_trip_requires_confirmed_return_semantics():
    from src.aviasales import normalize_offer
    assert normalize_offer(raw_offer(), query(trip_type='round_trip'), NOW) is None
    value = normalize_offer(raw_offer(return_at='2027-02-01T11:00:00+07:00', return_transfers=2), query(trip_type='round_trip'), NOW)
    assert value.return_date == date(2027, 2, 1)
    assert value.return_stops == 2


def test_key_excludes_price_and_special_flag_but_keeps_flight():
    from src.aviasales import normalize_offer
    normal = normalize_offer(raw_offer(), query(), NOW)
    special = normalize_offer(raw_offer(price=9000), query(kind='specials', trip_type=None), NOW)
    other = normalize_offer(raw_offer(flight_number='124'), query(), NOW)
    assert normal.key == special.key
    assert normal.key != other.key


def test_expired_and_outside_window_are_filtered_without_partial():
    payload = {'success': True, 'currency': 'rub', 'data': [raw_offer(expires_at='2026-12-05T00:00:00Z'), raw_offer(departure_at='2027-02-01T00:00:00Z')]}
    result = client(Session(response(payload=payload), response())).fetch(query(), NOW)
    assert result.status == 'ok'
    assert not result.offers


def test_retry_after_is_bounded():
    session = Session(response(429, headers={'Retry-After': '99999'}))
    result = client(session).fetch(query(), NOW)
    assert result.status == 'error'
    assert len(session.calls) == 1


def test_auth_error_is_not_retried_and_token_is_header_only():
    session = Session(response(401))
    c = client(session)
    result = c.fetch(query(), NOW)
    assert result.requests_count == 1
    assert 'test-private-token' not in str(result)
    assert 'test-private-token' not in session.calls[0][1]
    assert session.calls[0][2]['headers']['X-Access-Token'] == 'test-private-token'
    assert session.calls[0][2]['allow_redirects'] is False


def test_secrets_absent_from_errors():
    c = client(Session(*[requests.Timeout('test-private-token') for _ in range(3)]))
    result = c.fetch(query(), NOW)
    assert result.status == 'error'
    assert 'test-private-token' not in str(result)


def test_unknown_schema_is_not_no_tickets():
    result = client(Session(response(payload={'success': True, 'currency': 'rub', 'data': {}}))).fetch(query(), NOW)
    assert result.status == 'error'
    assert result.errors


def test_secret_or_external_link_is_not_stored():
    from src.aviasales import normalize_offer
    assert normalize_offer(raw_offer(link='https://evil.example/x'), query(), NOW).booking_url is None
    assert normalize_offer(raw_offer(link='/search/x?token=secret'), query(), NOW).booking_url is None


def test_exact_date_hot_query_uses_unique_true():
    session = Session(response())
    result = client(session).fetch(query(destination=None, end_exclusive=date(2026, 12, 7), unique=True), NOW)
    assert result.status == 'ok'
    assert session.calls[0][2]['params']['departure_at'] == '2026-12-06'
    assert session.calls[0][2]['params']['unique'] == 'true'


def test_huge_integral_price_is_rejected_without_aborting_good_rows():
    session=Session(response(payload={'success':True,'currency':'rub','data':[raw_offer(price=10**18),raw_offer()]}),response())
    result=client(session).fetch(query(),NOW)
    assert result.status=='partial'
    assert len(result.offers)==1 and result.offers[0].price==10000


def test_known_and_unknown_stops_are_distinct_stable_itineraries():
    from src.aviasales import normalize_offer
    a=normalize_offer(raw_offer(transfers=0),query(),NOW)
    b=normalize_offer(raw_offer(transfers=None),query(),NOW)
    assert a.key!=b.key


def test_long_retry_after_suspends_next_route_request():
    session=Session(response(429,headers={'Retry-After':'60'}))
    c=client(session)
    assert c.fetch(query(),NOW).status=='error'
    assert c.fetch(query(destination='MOW'),NOW).status=='error'
    assert len(session.calls)==1


def test_response_expiry_and_observation_use_current_page_clock():
    from datetime import timedelta
    payload={'success':True,'currency':'rub','data':[raw_offer(expires_at=(NOW+timedelta(minutes=2)).isoformat())]}
    result=client(Session(response(payload=payload),response()),clock=lambda:NOW+timedelta(minutes=5)).fetch(query(),NOW)
    assert result.status=='ok' and not result.offers
