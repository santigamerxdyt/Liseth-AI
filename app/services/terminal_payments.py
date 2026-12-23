"""Stripe Terminal in test mode only. A tap, an HTTP 200 and a webhook are never receipts."""
from contextlib import contextmanager
import os
import re
import sqlite3
import time
from uuid import uuid4

from fastapi import HTTPException
import stripe

from app.config import settings


def configuration():
    country = os.getenv("LISETH_TERMINAL_COUNTRY", "").strip().upper()
    reader = os.getenv("LISETH_TERMINAL_READER", "").strip()
    key = os.getenv("LISETH_TERMINAL_TEST_KEY", "").strip()
    if country != "US":
        return "REGION_UNSUPPORTED" if country else "REGION_REQUIRED"
    if not re.fullmatch(r"tmr_[a-zA-Z0-9_]+", reader) or not key.startswith("sk_test_"):
        return "CONFIGURATION_REQUIRED"
    return "TEST_CONFIGURED"


def _gateway():
    if configuration() != "TEST_CONFIGURED":
        raise HTTPException(503, "Se requiere Stripe Terminal de pruebas configurado para EE. UU. y USD.")
    return stripe.StripeClient(
        os.environ["LISETH_TERMINAL_TEST_KEY"].strip(), max_network_retries=0,
        http_client=stripe.RequestsClient(timeout=(4, 12)),
    ).v1, os.environ["LISETH_TERMINAL_READER"].strip()


@contextmanager
def _db():
    conn = sqlite3.connect(settings.DATA_DIR / "terminal_test.sqlite", timeout=4)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS operations(
                    id TEXT PRIMARY KEY, request TEXT UNIQUE NOT NULL, reader TEXT NOT NULL,
                    cents INTEGER NOT NULL, intent TEXT UNIQUE, status TEXT NOT NULL, created INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS events(
                    seq INTEGER PRIMARY KEY, operation TEXT NOT NULL, status TEXT NOT NULL,
                    event TEXT UNIQUE, recorded INTEGER NOT NULL);
            """)
            conn.execute("BEGIN IMMEDIATE")
            yield conn
    except sqlite3.Error as exc:
        raise HTTPException(503, "Registro de pagos no disponible. Conserva la referencia.") from exc
    finally:
        conn.close()


def _summary(row):
    return {"id": row["id"], "amount_minor": row["cents"], "currency": "USD", "sandbox": True,
            "status": row["status"], "created": row["created"]}


def history(limit=20):
    with _db() as db:
        return [_summary(r) for r in db.execute("SELECT * FROM operations ORDER BY rowid DESC LIMIT ?", (limit,))]


def _get(db, op):
    row = db.execute("SELECT * FROM operations WHERE id=?", (op,)).fetchone()
    if not row:
        raise HTTPException(404, "Operación desconocida.")
    return row


def _record(db, op, state, event=None):
    row = _get(db, op)
    if event and db.execute("SELECT 1 FROM events WHERE event=?", (event,)).fetchone():
        return _summary(row)
    old = row["status"]
    if (old in {"CANCELLED", "EXPIRED", "REFUNDED"} or
            old == "CAPTURED" and state not in {"REFUNDED", "REQUIRES_ACTION"} or
            old in {"AUTHORIZED", "PROCESSING", "FAILED"} and state == "PENDING"):
        state = old
    if state != old or event or state == "CREATED":
        db.execute("UPDATE operations SET status=? WHERE id=?", (state, op))
        db.execute("INSERT INTO events(operation,status,event,recorded) VALUES(?,?,?,?)",
                   (op, state, event, int(time.time())))
    return _summary(_get(db, op))


def _verify(intent, row):
    if (intent.get("livemode") is not False or not re.fullmatch(r"pi_[A-Za-z0-9_]+", intent.get("id") or "")
            or row["intent"] and row["intent"] != intent["id"]
            or intent.get("currency") != "usd" or intent.get("amount") != row["cents"]
            or (intent.get("metadata") or {}).get("liseth_operation") != row["id"]
            or "card_present" not in (intent.get("payment_method_types") or [])):
        raise HTTPException(502, "La respuesta no corresponde a esta operación de prueba.")


def _status(intent, row):
    _verify(intent, row)
    status = intent.get("status")
    if status == "succeeded":
        if intent.get("amount_received") != row["cents"]:
            raise HTTPException(502, "Importe recibido inconsistente.")
        charge = intent.get("latest_charge")
        if not isinstance(charge, dict) or charge.get("payment_intent") != row["intent"]:
            raise HTTPException(502, "No se pudo comprobar el cargo.")
        if charge.get("refunded") is True and charge.get("amount_refunded") == row["cents"]:
            return "REFUNDED"
        if charge.get("amount_refunded"):
            return "REQUIRES_ACTION"
        if charge.get("paid") is True and charge.get("captured") is True:
            return "CAPTURED"
        raise HTTPException(502, "Captura sin confirmar.")
    if status == "canceled":
        return "EXPIRED" if intent.get("cancellation_reason") in {"expired", "abandoned"} else "CANCELLED"
    if status == "requires_payment_method":
        return "FAILED" if intent.get("last_payment_error") else "PENDING"
    return {"requires_capture": "AUTHORIZED", "processing": "PROCESSING"}.get(status, "REQUIRES_ACTION")


def _uncertain(op):
    with _db() as db:
        row = _get(db, op)
        db.execute("INSERT INTO events(operation,status,recorded) VALUES(?,?,?)",
                   (op, "RECONCILE", int(time.time())))
        return {**_summary(row), "reconcile": True}


def create(reference, cents):
    api, reader = _gateway()
    if type(cents) is not int or not 50 <= cents <= 99999999:
        raise HTTPException(422, "Importe inválido.")
    with _db() as db:
        row = db.execute("SELECT * FROM operations WHERE request=?", (reference,)).fetchone()
        if row:
            if row["cents"] != cents or row["reader"] != reader:
                raise HTTPException(409, "Referencia ya usada con otros datos.")
            if row["intent"] or row["status"] != "CREATED":
                return _summary(row)
            if time.time() - row["created"] > 82800:
                raise HTTPException(409, "Conciliación manual requerida. No se reenviará la operación.")
            op = row["id"]
        else:
            op = uuid4().hex
            db.execute("INSERT INTO operations VALUES (?,?,?,?,NULL,'CREATED',?)",
                       (op, reference, reader, cents, int(time.time())))
            _record(db, op, "CREATED")
            row = _get(db, op)
    try:
        intent = api.payment_intents.create({
            "amount": cents, "currency": "usd", "payment_method_types": ["card_present"],
            "capture_method": "automatic", "metadata": {"liseth_operation": op},
        }, options={"idempotency_key": op + "-create"}).to_dict()
        _verify(intent, row)
        with _db() as db:
            current = _get(db, op)
            if current["intent"]:
                return _summary(current)
            db.execute("UPDATE operations SET intent=? WHERE id=?", (intent["id"], op))
            _record(db, op, "PENDING")
        if intent.get("status") == "requires_payment_method":
            api.terminal.readers.process_payment_intent(reader, {"payment_intent": intent["id"]},
                                                        options={"idempotency_key": op + "-process"})
    except stripe.StripeError:
        return _uncertain(op)
    return reconcile(op)


def reconcile(op, *, cancel=False, event=None):
    api, reader = _gateway()
    with _db() as db:
        row = _get(db, op)
        if not row["intent"] or row["reader"] != reader:
            raise HTTPException(409, "Revisa la referencia original y el terminal configurado.")
    try:
        if cancel:
            if row["status"] in {"CAPTURED", "REFUNDED", "CANCELLED", "EXPIRED"}:
                raise HTTPException(409, "La operación no admite cancelación.")
            device = api.terminal.readers.retrieve(reader).to_dict()
            action = device.get("action") or {}
            if action.get("status") == "in_progress":
                if (action.get("process_payment_intent") or {}).get("payment_intent") != row["intent"]:
                    raise HTTPException(409, "El lector está ocupado con otra operación.")
                api.terminal.readers.cancel_action(reader, options={"idempotency_key": op + "-stop"})
            api.payment_intents.cancel(row["intent"], options={"idempotency_key": op + "-cancel"})
        intent = api.payment_intents.retrieve(row["intent"], {"expand": ["latest_charge"]}).to_dict()
    except stripe.StripeError as exc:
        if event:
            raise HTTPException(503, "Conciliación temporalmente indisponible.") from exc
        return _uncertain(op)
    state = _status(intent, row)
    with _db() as db:
        return _record(db, op, state, event)


def webhook(body, signature):
    secret = os.getenv("LISETH_TERMINAL_WEBHOOK_SECRET", "").strip()
    if not secret:
        raise HTTPException(503, "Webhook de pruebas pendiente de configurar.")
    try:
        data = stripe.Webhook.construct_event(body, signature or "", secret).to_dict()
    except (ValueError, KeyError, AttributeError, TypeError, stripe.SignatureVerificationError) as exc:
        raise HTTPException(400, "Evento o firma inválidos.") from exc
    event = data.get("id")
    if data.get("livemode") is not False or not event:
        raise HTTPException(400, "Solo se aceptan eventos de prueba.")
    obj = (data.get("data") or {}).get("object") if isinstance(data.get("data"), dict) else None
    if not isinstance(obj, dict) or not isinstance(data.get("type"), str) or not isinstance(event, str):
        raise HTTPException(400, "Evento incompleto.")
    if data["type"].startswith("payment_intent."):
        intent = obj.get("id")
    elif data["type"] == "charge.refunded":
        intent = obj.get("payment_intent")
    elif data["type"].startswith("terminal.reader.action_"):
        intent = ((obj.get("action") or {}).get("process_payment_intent") or {}).get("payment_intent")
    else:
        return {"ignored": True}
    with _db() as db:
        if db.execute("SELECT 1 FROM events WHERE event=?", (event,)).fetchone():
            return {"duplicate": True}
        row = db.execute("SELECT id FROM operations WHERE intent=?", (intent,)).fetchone()
    if not row:
        return {"ignored": True}
    reconcile(row["id"], event=event)
    return {"ok": True}
