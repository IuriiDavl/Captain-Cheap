"""Probe safety tests use synthetic responses and never load the real token."""
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

import pytest
import requests

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'test_api.py'


@pytest.fixture
def probe():
    assert SCRIPT.exists(), 'API probe is not implemented yet'
    spec = importlib.util.spec_from_file_location('api_probe', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Response:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self.payload = {'success': True, 'data': [], 'currency': 'rub'} if payload is None else payload
        self.headers = headers or {}

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class Transport:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def make_client(probe, transport, **kwargs):
    return probe.Probe('synthetic-secret', session=transport, sleep=lambda _: None, interval=0, **kwargs)


def test_missing_token_fails_without_network(probe):
    transport = Transport()
    with pytest.raises(ValueError, match='AVIASALES_TOKEN'):
        probe.Probe('', session=transport)
    assert transport.calls == []


def test_env_file_is_loaded_without_overriding_environment(probe, tmp_path, monkeypatch):
    env = tmp_path / '.env'
    env.write_text('AVIASALES_TOKEN=file-value\n', encoding='utf-8')
    monkeypatch.delenv('AVIASALES_TOKEN', raising=False)
    assert probe.load_token(env) == 'file-value'
    monkeypatch.setenv('AVIASALES_TOKEN', 'environment-value')
    assert probe.load_token(env) == 'environment-value'


def test_redacts_token_in_http_error(probe):
    transport = Transport(requests.ConnectionError('https://host/?token=synthetic-secret'))
    result = make_client(probe, transport, attempts=1).fetch('prices_for_dates', {'origin': 'OVB'})
    assert result['status'] == 'network_error'
    assert 'synthetic-secret' not in json.dumps(result)
    url, options = transport.calls[0]
    assert 'synthetic-secret' not in url
    assert options['headers']['X-Access-Token'] == 'synthetic-secret'
    assert options['allow_redirects'] is False


def test_probe_stops_at_request_budget(probe):
    transport = Transport(Response(), Response())
    client = make_client(probe, transport, max_requests=1)
    assert client.fetch('prices_for_dates', {})['status'] == 'ok'
    assert client.fetch('prices_for_dates', {})['status'] == 'budget_exhausted'
    assert len(transport.calls) == 1


def test_retry_after_is_respected_and_counted(probe):
    delays = []
    transport = Transport(Response(429, headers={'Retry-After': '2'}), Response())
    client = probe.Probe('synthetic-secret', session=transport, sleep=delays.append, interval=0)
    result = client.fetch('prices_for_dates', {})
    assert result['status'] == 'ok'
    assert result['attempts'] == 2
    assert client.requests_count == 2
    assert 2 in delays


def test_retry_after_exceeding_wait_budget_does_not_retry(probe):
    transport = Transport(Response(429, headers={'Retry-After': '99999'}))
    result = make_client(probe, transport).fetch('prices_for_dates', {})
    assert result['status'] == 'rate_limited'
    assert len(transport.calls) == 1


@pytest.mark.parametrize('status', [401, 403])
def test_auth_error_is_not_retried(probe, status):
    transport = Transport(Response(status, {'error': 'synthetic-secret'}))
    client = make_client(probe, transport)
    result = client.fetch('prices_for_dates', {})
    assert result['status'] == 'auth_error'
    assert client.auth_failed
    assert len(transport.calls) == 1
    assert 'synthetic-secret' not in json.dumps(result)


def test_temporary_errors_stop_after_three_attempts(probe):
    transport = Transport(Response(503), requests.Timeout('synthetic-secret'), Response(500))
    client = make_client(probe, transport)
    assert client.fetch('prices_for_dates', {})['status'] == 'http_error'
    assert len(transport.calls) == 3


def test_retry_cannot_exceed_total_request_budget(probe):
    transport = Transport(Response(503))
    result = make_client(probe, transport, max_requests=1).fetch('prices_for_dates', {})
    assert result['status'] == 'budget_exhausted'
    assert len(transport.calls) == 1


@pytest.mark.parametrize('payload', [[], {'success': True, 'data': {}}, {'data': [None]}, ValueError('bad json')])
def test_unknown_schema_is_not_empty_success(probe, payload):
    result = make_client(probe, Transport(Response(payload=payload))).fetch('prices_for_dates', {})
    assert result['status'] in {'schema_error', 'json_error'}


def test_api_failure_is_not_empty_success(probe):
    result = make_client(probe, Transport(Response(payload={'success': False, 'data': []}))).fetch('prices_for_dates', {})
    assert result['status'] == 'api_error'


def test_empty_list_is_success(probe):
    result = make_client(probe, Transport(Response())).fetch('prices_for_dates', {})
    assert result['status'] == 'ok'
    assert result['records'] == []


def test_recursive_redaction_protects_saved_report(probe):
    value = {'link': 'https://x/?token=synthetic-secret', 'nested': ['synthetic-secret']}
    assert 'synthetic-secret' not in json.dumps(probe.redact(value, 'synthetic-secret'))


def test_matrix_covers_both_airports_and_six_month_boundary(probe):
    matrix = probe.build_matrix(date(2026, 12, 6), mode='matrix')
    for origin in ('OVB', 'BAX'):
        route_queries = [q for q in matrix if q['params'].get('origin') == origin and q['label'] == 'watchlist_month']
        assert {q['params']['destination'] for q in route_queries} == {'MOW', 'BKK', 'HKT', 'IST'}
        assert {q['params']['one_way'] for q in route_queries} == {'true', 'false'}
        assert {q['params']['departure_at'] for q in route_queries} == {
            '2026-12', '2027-01', '2027-02', '2027-03', '2027-04', '2027-05', '2027-06'}


def test_summary_distinguishes_missing_fields_and_window_boundary(probe):
    records = [
        {'origin': 'OVB', 'destination': 'MOW', 'price': 100, 'departure_at': '2026-12-06T15:00:00+07:00', 'transfers': 0},
        {'origin': 'OVB', 'destination': 'MOW', 'price': 80, 'departure_at': '2027-01-05T15:00:00+07:00'},
        {'origin': 'OVB', 'destination': 'MOW', 'price': 0, 'departure_at': 'bad'},
    ]
    stats = probe.summarize(records, date(2026, 12, 6))
    assert stats['in_30_days'] == 1
    assert stats['in_90_days'] == 2
    assert stats['missing_transfers'] == 2
    assert stats['invalid_core'] == 1
    assert stats['missing_freshness'] == 3


def test_pagination_fetches_until_empty_page(probe):
    row = {'origin': 'OVB', 'destination': 'MOW', 'price': 100, 'departure_at': '2026-12-09'}
    transport = Transport(Response(payload={'data': [row]}), Response())
    client = make_client(probe, transport)
    results = probe.fetch_pages(client, {'endpoint': 'prices_for_dates', 'label': 'hot', 'params': {'limit': 1}}, max_pages=3)
    assert [r['params']['page'] for r in results] == [1, 2]
    assert results[-1]['status'] == 'ok'


def test_page_cap_marks_incomplete_coverage(probe):
    transport = Transport(Response(payload={'data': [{'price': 100}]}))
    results = probe.fetch_pages(make_client(probe, transport), {'endpoint': 'prices_for_dates', 'label': 'hot', 'params': {'limit': 1}}, max_pages=1)
    assert results[-1]['pagination_truncated'] is True


def test_coverage_mode_tests_unique_routes_and_exact_dates(probe):
    matrix = probe.build_matrix(date(2026, 12, 6), mode='coverage')
    assert len(matrix) == 16
    assert all(q['params']['unique'] == 'true' for q in matrix)
    assert {q['params']['origin'] for q in matrix} == {'OVB', 'BAX'}
    assert {q['params']['one_way'] for q in matrix} == {'true', 'false'}
    assert any(q['params']['departure_at'] == '2026-12-06' for q in matrix)
    assert any(q['params'].get('page') == 2 for q in matrix)


def test_explicit_second_page_is_preserved(probe):
    transport = Transport(Response())
    results = probe.fetch_pages(make_client(probe, transport), {'endpoint': 'prices_for_dates', 'label': 'explicit_page', 'params': {'limit': 1000, 'page': 2}})
    assert results[0]['params']['page'] == 2


def test_window_mode_covers_exactly_thirty_days_across_year(probe):
    matrix = probe.build_matrix(date(2026, 12, 6), mode='window')
    assert len(matrix) == 120
    days = {q['params']['departure_at'] for q in matrix}
    assert len(days) == 30
    assert min(days) == '2026-12-06'
    assert max(days) == '2027-01-04'
    assert '2027-01-05' not in days
    assert all(q['params']['unique'] == 'true' for q in matrix)


def test_long_rate_limit_blocks_subsequent_probe_requests(probe):
    transport=Transport(Response(429,headers={'Retry-After':'60'}))
    c=make_client(probe,transport)
    assert c.fetch('prices_for_dates',{'origin':'OVB'})['status']=='rate_limited'
    assert c.fetch('prices_for_dates',{'origin':'BAX'})['status']=='rate_limited'
    assert len(transport.calls)==1


def test_unintended_truncation_makes_probe_cli_unsuccessful(probe,tmp_path,monkeypatch):
    monkeypatch.setattr(probe,'ROOT',tmp_path)
    monkeypatch.setattr(probe,'load_token',lambda:'synthetic-secret')
    monkeypatch.setattr(probe,'build_matrix',lambda *a:[{'endpoint':'prices_for_dates','label':'coverage_month','params':{'origin':'OVB'}}])
    monkeypatch.setattr(probe,'fetch_pages',lambda *a,**kw:[{'status':'ok','label':'coverage_month','params':{'origin':'OVB'},'records':[],'pagination_truncated':True}])
    assert probe.main(['--output',str(tmp_path/'.local/report.json')])==1
