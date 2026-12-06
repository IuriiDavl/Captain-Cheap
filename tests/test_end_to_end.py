from dataclasses import replace
from datetime import timedelta

from tests.helpers import NOW, offer


def test_two_runs_preserve_history_and_suppress_duplicates(tmp_path):
    from main import run_once
    from src.models import DeliveryResult, QueryResult
    import sqlite3
    class Source:
        def fetch(self, query, now):
            offers = [replace(offer(), observed_at=now)] if query.origin=='OVB' and query.destination=='BKK' else []
            return QueryResult(query, offers)
    class Telegram:
        def __init__(self): self.messages=[]
        def send_text(self,text):
            self.messages.append(text)
            return DeliveryResult(True)
    cfg=tmp_path/'config.yaml'
    cfg.write_text('hot_deals:\n  enabled: false\n',encoding='utf-8')
    tg=Telegram()
    kwargs=dict(config_path=cfg,database_path=tmp_path/'flights.db',client=Source(),telegram=tg)
    assert run_once(NOW,False,**kwargs)==0
    assert len(tg.messages)==2  # one merged alert and one daily summary
    assert run_once(NOW+timedelta(hours=1),False,**kwargs)==0
    assert len(tg.messages)==2
    assert run_once(NOW+timedelta(days=1),False,**kwargs)==0
    assert len(tg.messages)==3
    with sqlite3.connect(tmp_path/'flights.db') as db:
        assert db.execute('SELECT count(*) FROM price_history').fetchone()[0]==2


def test_partial_source_failure_preserves_healthy_routes(tmp_path):
    from main import run_once
    from src.models import QueryResult
    import sqlite3
    class Source:
        def fetch(self,query,now):
            if query.origin=='BAX': return QueryResult(query,status='error',errors=['network_error'])
            return QueryResult(query,[offer()] if query.destination=='BKK' else [])
    cfg=tmp_path/'config.yaml'
    cfg.write_text('hot_deals:\n  enabled: false\n',encoding='utf-8')
    assert run_once(NOW,True,config_path=cfg,database_path=tmp_path/'flights.db',client=Source())==1
    with sqlite3.connect(tmp_path/'flights.db') as db:
        assert db.execute('SELECT count(*) FROM price_history').fetchone()[0]==1
        assert db.execute('SELECT status FROM run_logs').fetchone()[0]=='degraded'
