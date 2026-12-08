from datetime import timedelta
from decimal import Decimal

from tests.helpers import NOW, offer
from tests.test_collector import rule


def test_hot_signals_require_matching_watchlist_filters():
    from src.detector import detect
    from src.models import AppConfig
    from tests.test_detector import history
    for changes in ({'destination': 'LED'}, {'origin': 'BAX'}, {'stops': 2},
                    {'departure_date': offer().departure_date + timedelta(days=10)}):
        value = offer(price=Decimal(100), is_special=True, **changes)
        assert detect(value, [rule(days_ahead=7)], history(), AppConfig()) is None
    assert detect(offer(is_special=True), [], [], AppConfig()) is None


def test_two_cheapest_per_route_and_type_keep_target_outside_selection():
    from src.detector import select_signals
    from src.models import Signal
    values = [Signal(offer(key=str(i), price=Decimal(100+i)), {'special', 'discount'}) for i in range(5)]
    values[3].reasons.add('target')
    values += [Signal(offer(key='bax', origin='BAX'), {'special'}),
               Signal(offer(key='rt', trip_type='round_trip'), {'special'})]
    selected = select_signals(list(reversed(values)))
    assert {s.offer.key: s.reasons for s in selected} == {
        '0': {'special', 'discount'}, '1': {'special', 'discount'},
        '3': {'target'}, 'bax': {'special'}, 'rt': {'special'}}


def test_top_two_are_chosen_before_delivery_dedup_without_backfill(tmp_path):
    from src.detector import select_signals
    from src.models import DeliveryResult, Signal
    from src.database import Database
    from src.telegram import deliver_signals
    db = Database(tmp_path/'flights.db')
    values = [Signal(offer(key=str(i), price=Decimal(100+i)), {'special'}) for i in range(4)]
    class Client:
        def __init__(self): self.calls = 0
        def send_text(self, text): self.calls += 1; return DeliveryResult(True)
    client = Client()
    selected = select_signals(values)
    assert deliver_signals(selected, db, client, NOW, Decimal(5)) == (2, 0)
    assert deliver_signals(select_signals(values), db, client, NOW, Decimal(5)) == (0, 0)
    assert client.calls == 2
    db.close()


def test_pipeline_filters_routes_and_caps_before_repeat_check(tmp_path):
    from main import run_once
    from src.models import DeliveryResult, QueryResult
    from tests.test_config import HEADER
    cfg = tmp_path/'config.yaml'
    cfg.write_text('notifications:\n  daily_summary: false\n', encoding='utf-8')
    watch = tmp_path/'watch.csv'
    watch.write_text(HEADER+'1,ALL,BKK,Bangkok,,30,one_way,1\n'
                     +'0,ALL,LED,Disabled,,30,one_way,1\n', encoding='utf-8')
    class Source:
        def fetch(self, query, now):
            return QueryResult(query, [offer(key=f'{query.origin}-{dest}-{i}', origin=query.origin,
                destination=dest, price=Decimal(100+i), is_special=True,
                departure_date=offer().departure_date+timedelta(days=i))
                for dest in ('BKK', 'LED') for i in range(5)])
    class Client:
        def __init__(self): self.messages = []
        def send_text(self, text): self.messages.append(text); return DeliveryResult(True)
    client = Client()
    kwargs = dict(config_path=cfg, watchlist_path=watch, database_path=tmp_path/'flights.db',
                  client=Source(), telegram=client, clock=lambda:NOW)
    assert run_once(NOW, False, **kwargs) == 0
    assert len(client.messages) == 4  # two for each ALL origin; no disabled LED
    assert all('LED' not in message for message in client.messages)
    assert run_once(NOW, False, **kwargs) == 0
    assert len(client.messages) == 4
