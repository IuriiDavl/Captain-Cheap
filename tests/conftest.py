import pytest


@pytest.fixture
def tracker_files(tmp_path):
    config=tmp_path/'fixture-config.yaml'
    config.write_text('hot_deals:\n  enabled: false\n',encoding='utf-8')
    watch=tmp_path/'fixture-watch.csv'
    watch.write_text('enabled,origin,destination,name,max_price,days_ahead,trip_type,max_stops\n'
                     '1,ALL,BKK,Бангкок,25000,180,one_way,1\n',encoding='utf-8')
    return {'config_path':config,'watchlist_path':watch,'database_path':tmp_path/'flights.db'}
