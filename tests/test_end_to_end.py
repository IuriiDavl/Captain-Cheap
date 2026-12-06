from dataclasses import replace
from datetime import timedelta

from tests.helpers import NOW, offer


def test_two_runs_preserve_history_and_suppress_duplicates(tmp_path, tracker_files):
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
    kwargs=dict(config_path=cfg,watchlist_path=tracker_files['watchlist_path'],database_path=tmp_path/'flights.db',client=Source(),telegram=tg,clock=lambda:NOW)
    assert run_once(NOW,False,**kwargs)==0
    assert len(tg.messages)==2  # one merged alert and one daily summary
    kwargs['clock']=lambda:NOW+timedelta(hours=1)
    assert run_once(NOW+timedelta(hours=1),False,**kwargs)==0
    assert len(tg.messages)==2
    kwargs['clock']=lambda:NOW+timedelta(days=1)
    assert run_once(NOW+timedelta(days=1),False,**kwargs)==0
    assert len(tg.messages)==3
    from src.database import Database
    from src.comparison import comparison_key
    from src.config import local_today
    db=Database(tmp_path/'flights.db')
    day=local_today(NOW+timedelta(days=1),'Asia/Novosibirsk')
    historical=db.history_daily_minima(comparison_key(offer(),day),day,90)
    assert len(historical)==1
    assert historical[0].price==10000
    db.close()


def test_partial_source_failure_preserves_healthy_routes(tmp_path, tracker_files):
    from main import run_once
    from src.models import QueryResult
    import sqlite3
    class Source:
        def fetch(self,query,now):
            if query.origin=='BAX': return QueryResult(query,status='error',errors=['network_error'])
            return QueryResult(query,[offer()] if query.destination=='BKK' else [])
    cfg=tmp_path/'config.yaml'
    cfg.write_text('hot_deals:\n  enabled: false\n',encoding='utf-8')
    assert run_once(NOW,True,config_path=cfg,watchlist_path=tracker_files['watchlist_path'],database_path=tmp_path/'flights.db',client=Source(),clock=lambda:NOW)==1
    with sqlite3.connect(tmp_path/'flights.db') as db:
        assert db.execute('SELECT count(*) FROM price_history').fetchone()[0]==1
        assert db.execute('SELECT status FROM run_logs').fetchone()[0]=='degraded'


def test_csv_disable_add_and_price_change_apply_on_next_run(tmp_path):
    from main import run_once
    from src.models import DeliveryResult, QueryResult
    from tests.test_config import HEADER
    class Source:
        def __init__(self): self.destinations=[]
        def fetch(self,query,now):
            self.destinations.append(query.destination)
            return QueryResult(query,[offer(key=query.destination,origin=query.origin,destination=query.destination,
                                           price=__import__('decimal').Decimal(6000),stops=0)])
    class Telegram:
        def __init__(self): self.messages=[]
        def send_text(self,text): self.messages.append(text); return DeliveryResult(True)
    cfg=tmp_path/'config.yaml'; cfg.write_text('hot_deals:\n  enabled: false\n',encoding='utf-8')
    watch=tmp_path/'watch.csv'
    watch.write_text(HEADER+'1,OVB,BKK,Bangkok,5000,30,one_way,1\n',encoding='utf-8')
    source=Source(); tg=Telegram()
    kwargs=dict(config_path=cfg,watchlist_path=watch,database_path=tmp_path/'flights.db',client=source,telegram=tg,clock=lambda:NOW)
    assert run_once(NOW,False,**kwargs)==0
    assert len(tg.messages)==1  # summary only: target not reached
    watch.write_text(HEADER+'0,OVB,BKK,Bangkok,5000,30,one_way,1\n',encoding='utf-8')
    assert run_once(NOW+timedelta(hours=1),False,**kwargs)==0
    assert source.destinations==['BKK']
    watch.write_text(HEADER+'1,BAX,MOW,Moscow,8000,30,one_way,0\n',encoding='utf-8')
    assert run_once(NOW+timedelta(hours=2),False,**kwargs)==0
    assert source.destinations==['BKK','MOW']
    assert len(tg.messages)==2 and 'Целевая цена' in tg.messages[-1]


def test_ten_day_archive_enables_historical_signal_without_target(tmp_path):
    from main import run_once
    from src.models import DeliveryResult, QueryResult
    from src.database import Database
    from src.config import local_today
    from tests.test_config import HEADER
    from tests.test_database import collection
    from decimal import Decimal
    path=tmp_path/'flights.db'; db=Database(path)
    for days in range(1,11):
        observed=NOW-timedelta(days=days)
        historical=offer(observed_at=observed,departure_date=local_today(observed,'Asia/Novosibirsk')+timedelta(days=4))
        db.save_collection(str(days),collection(historical))
    db.prune(NOW); db.close()
    class Source:
        def fetch(self,query,now): return QueryResult(query,[offer(price=Decimal(7000))])
    class Telegram:
        def __init__(self): self.messages=[]
        def send_text(self,text): self.messages.append(text); return DeliveryResult(True)
    cfg=tmp_path/'config.yaml'; cfg.write_text('hot_deals:\n  enabled: false\n',encoding='utf-8')
    watch=tmp_path/'watch.csv'; watch.write_text(HEADER+'1,OVB,BKK,Bangkok,,30,one_way,1\n',encoding='utf-8')
    tg=Telegram()
    assert run_once(NOW,False,config_path=cfg,watchlist_path=watch,database_path=path,client=Source(),telegram=tg,clock=lambda:NOW)==0
    alerts=[text for text in tg.messages if text.startswith('🔥')]
    assert len(alerts)==1
    assert 'Сильная скидка' in alerts[0]
    assert 'Историческая медиана: 10 000 ₽' in alerts[0]
