import json
from dataclasses import replace
from src.models import CollectionResult
from tests.test_alerts import row, CFG
from tests.helpers import NOW


def test_public_payload(tmp_path):
    from src.export import export_board
    output = tmp_path/'data.json'
    view = row(18000, 18500, 19000)
    view.offers[1] = replace(view.offers[1], booking_url='https://aviasales.ru.evil/private', airline='private')
    export_board([view], NOW, output)
    data = json.loads(output.read_text(encoding='utf-8'))
    assert data['schemaVersion'] == 1 and len(data['routes']) == 1
    route = data['routes'][0]
    assert len(route['offers']) == 3 and route['offers'][0]['priceKop'] == 1800000
    assert route['offers'][1]['bookingUrl'] is None and 'private' not in str(data)
    assert route['budgetKop'] == 2500000
    bad = tmp_path/'failed.json'
    export_board([replace(view, status='error')], NOW, bad)
    assert not bad.exists()


def test_sparse_history(tmp_path):
    from src.models import DailySnapshot, Signal
    from src.database import Database
    from src.export import export_board
    from datetime import timedelta
    db = Database(tmp_path/'history.db')
    view = row(18000)
    o = view.offers[0]
    db.save_snapshots([DailySnapshot(view.rule.rule_id, NOW.date()-timedelta(days=d), 'ok', o) for d in (0, 2)])
    output = tmp_path/'data.json'
    export_board([view], NOW, output, db=db, signals=[Signal(o, {'discount'}, discount_percent=35, observation_days=9)])
    route = json.loads(output.read_text(encoding='utf-8'))['routes'][0]
    assert len(route['history']) == 2 and route['offers'][0]['discountPercent'] is None
    db.close()


def test_export_never_overwrites_inputs(tmp_path, tracker_files):
    from main import run_once
    class NoCalls:
        def fetch(self, *args):
            raise AssertionError('unsafe output must be rejected before collection')
    for output in (tracker_files['config_path'], tracker_files['watchlist_path'],tmp_path/'db.json'):
        params = dict(tracker_files, database_path=tmp_path/'db.json')
        assert run_once(NOW, True, **params, client=NoCalls(), site_output=output, clock=lambda: NOW) == 2


def test_snapshot_tie_break():
    from src.summary import build_snapshots
    from datetime import timedelta
    view = row(18000,18000)
    later = replace(view.offers[0], departure_date=NOW.date()+timedelta(days=12))
    key = view.rule.rule_id
    data = CollectionResult([], [later,view.offers[1]], {key:['0','1']}, {key:'ok'})
    assert build_snapshots(data,[view.rule],NOW.date())[0].offer == view.offers[1]



def test_smart_and_shadow_workflow(tmp_path, tracker_files):
    from main import run_once
    from src.models import DeliveryResult, QueryResult
    from tests.helpers import offer
    from datetime import date
    messages = []
    class Source:
        def fetch(self, query, now):
            return QueryResult(query, [
                offer(origin=query.origin, key=query.origin+'1', departure_date=date(2027,3,12), price=21000),
                offer(origin=query.origin, key=query.origin+'2', departure_date=date(2027,2,12), price=22000)])
    class Client:
        def send_text(self, text):
            messages.append(text)
            return DeliveryResult(True)
    output = tmp_path/'data.json'
    for mode in ('shadow','smart'):
        tracker_files['config_path'].write_text(f'hot_deals:\n  enabled: false\nnotifications:\n  mode: {mode}\n')
        tracker_files['database_path'] = tmp_path/(mode+'.db')
        args = dict(**tracker_files, client=Source(), telegram=Client(), clock=lambda:NOW, site_output=output)
        assert run_once(NOW, True, **args) == 0
        assert not messages
        assert run_once(NOW, False, **args) == 0
        assert run_once(NOW, False, **args) == 0
        assert len(messages) == (5 if mode == 'shadow' else 1)
        if mode == 'smart':
            assert 'Раньше на 28 дн.' in messages[0] and 'доплата 1 000 ₽' in messages[0]
        data = json.loads(output.read_text(encoding='utf-8'))
        assert len(data['routes']) == 2 and data['routes'][0]['offers'][1]['earlier']
        messages.clear()
