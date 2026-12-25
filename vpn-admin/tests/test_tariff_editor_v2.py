"""Owner controls must edit all supported device counts without orphaned anchors."""

from html.parser import HTMLParser

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient


def test_owner_editor_exposes_six_presets_and_thirty_device_price_rows(monkeypatch):
    from app.database import db
    from app.routers.tariffs_admin import register

    class Controls(HTMLParser):
        def __init__(self):
            super().__init__()
            self.controls = {}

        def handle_starttag(self, tag, attributes):
            row = dict(attributes)
            if tag in ('input', 'output') and row.get('id'):
                self.controls[row['id']] = (tag, row)

    monkeypatch.setattr(db, 'get_session', lambda _request: {
        'user_id': 5, 'role': 'owner', 'mfa_verified': True, 'csrf': 'fixture',
    })
    router = APIRouter(prefix='/admin')
    register(router)
    app = FastAPI()
    app.include_router(router)
    response = TestClient(app).get('/admin/tariffs')
    assert response.status_code == 200
    parsed = Controls()
    parsed.feed(response.text)
    for code in ('start', 'plus', 'pro', 'family', 'max', 'ultra'):
        assert parsed.controls[f'preset-{code}-rubles'][0] == 'input'
    for devices in range(1, 31):
        for currency in ('rubles', 'stars'):
            tag, control = parsed.controls[f'custom-{devices}-{currency}']
            if devices in (1, 3, 5, 10, 20, 30):
                assert tag == 'output'
            else:
                assert tag == 'input' and control['min'] == '1' and control['step'] == '1'
    assert '21 устройство' in response.text
    assert '22 устройства' in response.text
