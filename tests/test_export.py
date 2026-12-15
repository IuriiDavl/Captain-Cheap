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
