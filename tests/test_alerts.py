from decimal import Decimal
from src.board import RouteView
from src.models import AppConfig, Signal, WatchRule, DeliveryResult
from src.database import Database
from tests.helpers import NOW, offer

RULE = WatchRule('OVB', 'BKK', 'Бангкок', Decimal(25000), 180, 'one_way', 1)
CFG = AppConfig()


def row(*prices):
    return RouteView(RULE, 'ok' if prices else 'empty',
                     [offer(key=str(i), price=Decimal(p)) for i, p in enumerate(prices)])


def test_recovery_and_retry(tmp_path):
    from src.alerts import dispatch
    class Client:
        ok = True
        def send_text(self, text):
            messages.append(text)
            return DeliveryResult(self.ok)
    db = Database(tmp_path/'db')
    client = Client()
    messages = []
    def run(view):
        return dispatch([view], [], db, client, CFG, lambda: NOW, False)
    run(row(26000))
    messages.clear()
    client.ok = False
    assert run(row(20000))[1] == 1
    client.ok = True
    for view in (row(20000), row(), row(*([20000]*10)), row(19001), row(19000)):
        run(view)
    assert len(messages) == 3 and messages[0] == messages[1]
    assert '19 000 ₽' in messages[-1]
    db.close()


def test_independent_reasons():
    from src.alerts import AlertState, decide, acknowledge
    state = AlertState(within=False, direct=False)
    view = row(28000)
    sig = Signal(view.offers[0], {'special', 'discount', 'historical_low'})
    events = decide(view, [sig], state, CFG)
    assert len(events) == 1 and events[0].signal.reasons == sig.reasons
    acknowledge(state, events[0])
    assert not decide(view, [sig], state, CFG)
    view.offers[:] = [offer(stops=0)]
    assert decide(view, [], state, CFG)[0].signal.reasons == {'target', 'direct'}


def test_earlier_departure():
    from src.board import earlier_option
    from src.alerts import AlertState, decide, acknowledge
    from datetime import date
    from dataclasses import replace
    def flight(key, price, month, day):
        return offer(key=key, price=Decimal(price), departure_date=date(2027, month, day))
    base = flight('base', 21000, 3, 12)
    early = flight('early', 22050, 2, 12)
    view = RouteView(RULE, 'ok', [base, flight('near', 21005, 3, 6), early, flight('high', 22051, 1, 1)])
    assert earlier_option(view, NOW.date(), CFG) == early
    assert earlier_option(replace(view, rule=replace(RULE, max_price=21500)), NOW.date(), CFG) is None
    state = AlertState(within=True, baseline='21000')
    event, = decide(view, [], state, CFG)
    assert event.signal.reasons == {'earlier'}
    acknowledge(state, event)
    assert not decide(view, [], state, CFG)
    view.offers.append(flight('next', 22050, 2, 11))
    assert not decide(view, [], state, CFG)
    view.offers.append(flight('week', 22050, 2, 5))
    assert decide(view, [], state, CFG)[0].signal.offer.key == 'week'


def test_digest_and_expiration(tmp_path):
    from dataclasses import replace
    from src.alerts import dispatch
    from src.summary import format_digest
    messages = []
    class Client:
        def send_text(self, text):
            messages.append(text)
            return DeliveryResult(True)
    db = Database(tmp_path/'db')
    expired = row(22000)
    expired.offers[0] = offer(key='expired', expires_at=NOW)
    other = replace(row(21000), rule=replace(RULE, max_price=Decimal(23000)))
    rows = [expired, other]
    dispatch(rows, [], db, Client(), CFG, lambda: NOW, False, format_digest(rows, NOW.date()))
    assert len(messages) == 1 and messages[0].count('21 000 ₽') == 1
    assert '10 000 ₽' not in messages[0]
    assert db.alert_state('smart', RULE.rule_id)['within'] is None
    assert db.alert_state('smart', other.rule.rule_id)['within']
    db.close()


def test_overlapping_rules_and_changed_dates(tmp_path):
    from dataclasses import replace
    from datetime import timedelta
    from src.alerts import dispatch
    messages = []
    class Client:
        def send_text(self, text):
            messages.append(text)
            return DeliveryResult(True)
    db = Database(tmp_path/'db')
    for index, price in enumerate((21000,19000)):
        view = row(price)
        view.offers[0] = replace(view.offers[0], departure_date=NOW.date()+timedelta(days=10+index))
        second = replace(view, rule=replace(RULE, max_price=Decimal(23000)))
        dispatch([view,second], [], db, Client(), CFG, lambda: NOW, False)
    assert '23 000 ₽' in messages[0] and '25 000 ₽' in messages[0]
    assert 'дата изменилась' in messages[1]
    db.close()
