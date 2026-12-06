from decimal import Decimal

from tests.helpers import NOW, offer


def test_five_percent_drop_uses_last_successfully_sent_price():
    from src.models import Signal
    from src.telegram import should_notify
    assert should_notify(Signal(offer(), {'target'}), None, Decimal(5))
    assert should_notify(Signal(offer(price=Decimal(9500)), {'target'}), Decimal(10000), Decimal(5))
    assert not should_notify(Signal(offer(price=Decimal(9501)), {'target'}), Decimal(10000), Decimal(5))
    assert not should_notify(Signal(offer(), {'target','special'}), Decimal(10000), Decimal(5))


def test_failed_delivery_can_retry_and_success_is_not_repeated(tmp_path):
    from src.database import Database
    from src.models import DeliveryResult, Signal
    from src.telegram import deliver_signals
    db = Database(tmp_path/'flights.db')
    class Client:
        def __init__(self): self.calls = 0
        def send_text(self,text):
            self.calls += 1
            return DeliveryResult(self.calls != 1, 'network_error' if self.calls==1 else None)
    client = Client()
    signals = [Signal(offer(is_special=True), {'special','target'})]
    assert deliver_signals(signals,db,client,NOW,Decimal(5)) == (0,1)
    assert db.last_sent_price('fare') is None
    assert deliver_signals(signals,db,client,NOW,Decimal(5)) == (1,0)
    assert db.last_sent_price('fare') == 10000
    assert deliver_signals(signals,db,client,NOW,Decimal(5)) == (0,0)
    assert client.calls == 2
    db.close()


def test_dry_run_does_not_acknowledge_notifications(tmp_path):
    from src.database import Database
    from src.models import Signal
    from src.telegram import deliver_signals
    db=Database(tmp_path/'flights.db')
    assert deliver_signals([Signal(offer(),{'target'})],db,None,NOW,Decimal(5),dry_run=True)==(0,0)
    assert db.last_sent_price('fare') is None
    db.close()
