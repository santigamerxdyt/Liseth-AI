"""Boundary tests with disconnected hardware and local records. Never contact a payment network."""
import asyncio
import json
import sqlite3
from types import SimpleNamespace
from uuid import uuid4

import ndef
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services import nfc_hardware as hw, terminal_payments as terminal
from app.services.nfc_service import NFCService
from app.services.saas_service import _checkout_event, _require_receipt


def test_ndef_roundtrip_and_corruption():
    encoded = b"".join(ndef.message_encoder([ndef.TextRecord("Español"), ndef.UriRecord("https://example.org")]))
    result = hw.decode_ndef(encoded)
    assert result[0]["data"] == "Español" and result[1]["data"] == "https://example.org"
    for content in (b"", b"\x00", encoded[:-2], bytes(10241)):
        with pytest.raises(ValueError):
            hw.decode_ndef(content)


@pytest.mark.asyncio
async def test_ndef_timeout_disconnect_cleanup_and_recovery(monkeypatch):
    closed = []
    sensor = SimpleNamespace(subscribe_for_message=lambda *_: 0, stop_subscribing_for_message=closed.append)
    monkeypatch.setattr(hw, "_device", lambda: sensor)
    for disconnect, expected in [(False, 408), (True, 499)]:
        with pytest.raises(HTTPException) as caught:
            await hw.exchange(lambda: asyncio.sleep(0, result=disconnect), timeout=0)
        assert caught.value.status_code == expected

    def deliver(kind, callback):
        callback(None, SimpleNamespace(data=b"".join(ndef.message_encoder([ndef.TextRecord("<b>Hola</b>")]))))
        return 3
    sensor.subscribe_for_message = deliver
    res = await hw.exchange(None)
    assert res["records"][0]["data"] == "<b>Hola</b>" and closed == [0, 0, 3]


def test_badge_no_privileges_or_leaked_secrets(monkeypatch):
    svc = NFCService()
    badge = svc.enroll_security_badge("test")
    svc.generate_tag_challenge("TEST")
    assert not svc.verify_security_badge("test")["authorized"]
    dash = json.dumps(svc.get_creator_dashboard())
    assert "last_challenge" not in dash and badge["secret_hash"] not in dash
    badge["deadline"] = 0
    assert not svc.verify_tag_challenge("TEST", "wrong")["ok"]
    assert "last_challenge" not in badge


def test_no_terminal_without_test_configuration(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setenv("LISETH_TERMINAL_COUNTRY", "CO")
    assert terminal.configuration() == "REGION_UNSUPPORTED"
    monkeypatch.setenv("LISETH_TERMINAL_COUNTRY", "US")
    monkeypatch.delenv("LISETH_TERMINAL_TEST_KEY", raising=False)
    with pytest.raises(HTTPException) as caught:
        terminal.create(str(uuid4()), 105)
    assert caught.value.status_code == 503 and not list(tmp_path.iterdir())


def test_no_unconfirmed_commercial_benefits(signed_webhook):
    client = TestClient(app)
    reg = client.post("/api/saas/auth/register", json={"email": f"{uuid4().hex}@example.org", "password": "Demo!2026-test"})
    headers = {"X-SaaS-Token": reg.json()["token"]}
    for path, params in [("billing/checkout", {"plan_code":"PRO", "external_tx_id":"client_reference"}),
                         ("credits/topup", {"pack_code":"PACK_1K"})]:
        assert client.post("/api/saas/" + path, headers=headers, json=params).status_code == 503
    event = {"id": "evt_repeat", "type": "checkout.session.completed",
             "data":{"object":{"user_id":reg.json()["user"]["id"], "plan_code":"PRO"}}}
    assert signed_webhook(client, event).status_code == 400
    with pytest.raises(HTTPException):
        _require_receipt("refund")
    with pytest.raises(HTTPException):
        _require_receipt("subscription", amount=10, receipt={"amount_total": 1})
    with pytest.raises(HTTPException):
        _checkout_event({**event, "livemode":True, "data":{"object":{"livemode":True,"payment_status":"unpaid"}}})
    assert client.get("/api/saas/billing/history", headers=headers).json()["payments"] == []


def test_terminal_signature_required(monkeypatch):
    import secrets
    monkeypatch.setenv("LISETH_TERMINAL_WEBHOOK_SECRET", secrets.token_hex(32))
    response = TestClient(app).post("/api/nfc/payments/webhook", json={"status":"CAPTURED"})
    assert response.status_code == 400


def test_terminal_record_deduplication_and_no_regression(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    with terminal._db() as db:
        db.execute("INSERT INTO operations VALUES ('one','r','reader',120,NULL,'CREATED',1)")
        terminal._record(db, "one", "PENDING", "evt_a")
        terminal._record(db, "one", "PROCESSING", "evt_a")
        assert terminal._get(db, "one")["status"] == "PENDING"
        terminal._record(db, "one", "CANCELLED", "evt_b")
    with terminal._db() as db:
        assert terminal._record(db, "one", "PENDING")["status"] == "CANCELLED"
        assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 2
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO operations VALUES ('two','r','reader',120,NULL,'CREATED',1)")


def test_terminal_state_contract():
    row = {"id":"one", "cents":225, "intent":"pi_contract"}
    record = {"id":row["intent"], "livemode":False, "currency":"usd", "amount":225,
              "payment_method_types":["card_present"], "metadata":{"liseth_operation":"one"}}
    for status, expected in [("processing","PROCESSING"), ("requires_capture","AUTHORIZED"),
                             ("requires_action","REQUIRES_ACTION"), ("canceled","CANCELLED")]:
        assert terminal._status({**record,"status":status}, row) == expected
    assert terminal._status({**record,"status":"requires_payment_method","last_payment_error":{"code":"denied"}}, row) == "FAILED"
    assert terminal._status({**record,"status":"canceled","cancellation_reason":"expired"}, row) == "EXPIRED"
    capture = {**record,"status":"succeeded","amount_received":225,
               "latest_charge":{"payment_intent":row["intent"],"paid":True,"captured":True}}
    for override in ({"currency":"cop"}, {"amount":200}, {"livemode":True}, {"amount_received":0},
                     {"latest_charge":None}, {"id":"pi_other"}, {"metadata":{}}):
        with pytest.raises(HTTPException):
            terminal._status({**capture, **override}, row)
    assert terminal._status(capture, row) == "CAPTURED"
    capture["latest_charge"].update(refunded=True, amount_refunded=225)
    assert terminal._status(capture, row) == "REFUNDED"


@pytest.mark.asyncio
async def test_tool_without_result_never_reports_success(monkeypatch):
    from app.services.action_dispatcher import action_dispatcher
    from app.services.capabilities import registry
    monkeypatch.setattr("app.actions.open_app.open_app", lambda **_: None)
    answer = await action_dispatcher.execute_tool("open_app", {"app_name":"example-private-input"})
    assert answer.startswith("Error ejecutando")
    catalog = registry()
    entry = catalog["capabilities"]["open_app"]
    assert entry["result"] == "ERROR" and entry["last_run"] and entry["permissions"]
    assert "example-private-input" not in json.dumps(catalog)


def test_registry_and_native_outputs(tmp_path, monkeypatch):
    monkeypatch.setenv("LISETH_WORKSPACE_ROOTS", str(tmp_path))
    from zipfile import ZipFile
    from app.actions.file_processor import _process_archive, file_processor
    from app.services.document_writer import render_document
    client = TestClient(app)
    assert client.get("/api/system/capabilities").status_code == 401
    client.post("/api/auth/login", json={"pin":settings.JARVIS_ACCESS_PIN})
    catalog = client.get("/api/system/capabilities").json()
    assert len(catalog["capabilities"]) >= 200
    formats = catalog["file_formats"]
    for ext in "txt md csv tsv json xml yaml yml html css js ts py java c cpp".split():
        assert "write_utf8" in formats[ext]["operations"]
        assert render_document("prueba."+ext, "áé\n").decode() == "áé\n"
    archive = tmp_path / "test.zip"
    with ZipFile(archive, "w") as f:
        f.writestr("prueba.txt", b"test")
    assert "prueba.txt" in _process_archive(archive, "list", {})
    unsupported = tmp_path / "test.undefinedformat"
    unsupported.write_text("secreto")
    assert "Formato desconocido" in file_processor({"file_path":str(unsupported)})


def test_host_nfc_private_link_and_consent():
    client = TestClient(app)
    client.post("/api/auth/login", json={"pin": settings.JARVIS_ACCESS_PIN})
    private = {"short_code": "private-test", "destination_url":"https://example.org/", "title":"Privado",
               "requires_auth":True}
    assert client.post("/api/nfc/links", json=private).status_code == 200
    guest = TestClient(app)
    assert guest.get("/api/nfc/l/private-test").status_code == 403
    assert client.post("/api/nfc/links", json={**private,"destination_url":"javascript:void(0)"}).status_code == 422
    intent = client.post("/api/nfc/files/intent", json={"file_name":"a.txt","file_url":"https://example.org/a"}).json()["file_transfer"]
    path = "/api/nfc/files/download/" + intent["access_token"]
    assert guest.get(path).status_code == 400
    assert guest.post("/api/nfc/files/consent/" + intent["id"]).status_code == 401
    assert client.post("/api/nfc/files/consent/" + intent["id"]).json()["path"] == path
    assert guest.get(path).json()["file_url"] == "https://example.org/a"
    assert guest.get(path).status_code == 400
