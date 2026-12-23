"""Inventario PC/SC. No abre tarjetas, envía APDU ni exporta ATR o UID."""
import asyncio
import ctypes as ct
import threading
import time
import sys
from ctypes import wintypes as win


class _State(ct.Structure):
    _fields_ = [
        ("reader", win.LPCWSTR), ("user", ct.c_void_p),
        ("current", win.DWORD), ("event", win.DWORD),
        ("size", win.DWORD), ("atr", ct.c_ubyte * 36),
    ]


def inventory():
    result = {"state": "UNAVAILABLE", "readers": [], "emv": False, "ndef": False}
    if sys.platform != "win32":
        return result
    context = ct.c_size_t()
    try:
        api = ct.WinDLL("winscard.dll", winmode=0x800)
        code = api.SCardEstablishContext(0, None, None, ct.byref(context))
        if code:
            return {**result, "state": "SERVICE_ERROR", "code": hex(code & 0xffffffff)}
        try:
            size = win.DWORD()
            code = api.SCardListReadersW(context, None, None, ct.byref(size))
            if code & 0xffffffff == 0x8010002e or not code and not size.value:
                return {**result, "state": "NO_READER"}
            if code or size.value > 65536:
                return {**result, "state": "LIST_ERROR"}
            names = ct.create_unicode_buffer(size.value)
            if api.SCardListReadersW(context, None, names, ct.byref(size)):
                return {**result, "state": "RETRY"}
            for name in filter(None, names[:].split("\0")):
                state = _State(reader=name)
                code = api.SCardGetStatusChangeW(context, 0, ct.byref(state), 1)
                unavailable = bool(code or state.event & 0x0c)
                result["readers"].append({
                    "name": name, "contactless_hint": "contactless" in name.lower(),
                    "available": not unavailable,
                    "present": None if unavailable else bool(state.event & 0x20),
                })
            result["state"] = "DETECTED" if any(r["available"] for r in result["readers"]) else "UNAVAILABLE"
        finally:
            api.SCardReleaseContext(context)
    except OSError:
        result["state"] = "DRIVER_ERROR"
    return result


def _device():
    from winrt.windows.networking.proximity import ProximityDevice
    return ProximityDevice.get_default()


def proximity():
    try:
        device = _device()
        if device:
            return {"state": "AVAILABLE", "max_bytes": device.max_message_bytes}
        return {"state": "UNAVAILABLE"}
    except ImportError:
        return {"state": "MISSING_DRIVER_OR_LIBRARY"}
    except (RuntimeError, OSError):
        return {"state": "ACCESS_ERROR"}


def decode_ndef(data):
    """Only display inert text, vCards and URLs. Never execute tag contents."""
    import ndef
    if not 0 < len(data) <= 10240:
        raise ValueError("Longitud NDEF inválida")
    decoded = []
    try:
        for record in ndef.message_decoder(data, errors="strict"):
            if len(decoded) >= 16:
                raise ValueError("Demasiados registros")
            if isinstance(record, ndef.TextRecord):
                decoded.append({"recordType": "text", "data": record.text[:2048]})
            elif isinstance(record, ndef.UriRecord):
                decoded.append({"recordType": "url", "data": record.uri[:2048]})
            elif record.type.lower() in {"text/vcard", "text/x-vcard"}:
                decoded.append({"recordType": "vcard", "data": record.data.decode("utf-8")[:2048]})
            else:
                decoded.append({"recordType": "unknown", "data": "Contenido no compatible"})
    except (ndef.DecodeError, UnicodeError, IndexError) as exc:
        raise ValueError("NDEF inválido") from exc
    if not decoded:
        raise ValueError("NDEF vacío")
    return decoded


_busy = threading.Lock()


async def exchange(disconnected, vcard=None, timeout=15):
    """Single, cancellable subscription or publication with a bounded lifetime."""
    from fastapi import HTTPException
    if not _busy.acquire(blocking=False):
        raise HTTPException(409, "El sensor NFC está ocupado.")
    token = None
    done = threading.Event()
    result = {}

    def received(sender, message):
        if done.is_set():
            return
        try:
            result["records"] = decode_ndef(bytes(message.data))
        except Exception:
            result["error"] = True
        finally:
            done.set()

    def transmitted(sender, message_id):
        done.set()

    try:
        device = _device()
        if device is None:
            raise HTTPException(503, "Windows no detecta un sensor de proximidad.")
        if vcard is None:
            token = device.subscribe_for_message("NDEF", received)
        else:
            import ndef
            from winrt.windows.storage.streams import DataWriter
            encoded = b"".join(ndef.message_encoder([ndef.Record("text/vcard", "", vcard.encode("utf-8"))]))
            if len(encoded) > device.max_message_bytes:
                raise HTTPException(413, "La tarjeta de contacto excede el límite del dispositivo.")
            writer = DataWriter()
            writer.write_bytes(encoded)
            token = device.publish_binary_message("NDEF:WriteTag", writer.detach_buffer(), transmitted)
        deadline = time.monotonic() + timeout
        while not done.is_set():
            if await disconnected():
                raise HTTPException(499, "Cliente desconectado.")
            if time.monotonic() >= deadline:
                raise HTTPException(408, "Sin confirmación del sensor. Comprueba la etiqueta antes de repetir.")
            await asyncio.sleep(0.1)
        if result.get("error"):
            raise HTTPException(422, "El dispositivo recibió un mensaje NDEF inválido.")
        return {"ok": True, "status": "READ" if vcard is None else "TRANSMITTED", **result}
    except (ImportError, RuntimeError, OSError) as exc:
        raise HTTPException(503, "Sensor no disponible. Comprueba permisos y conexión.") from exc
    finally:
        try:
            if token is not None:
                if vcard is None:
                    device.stop_subscribing_for_message(token)
                else:
                    device.stop_publishing_message(token)
        except (OSError, RuntimeError) as exc:
            raise HTTPException(503, "Se perdió el sensor durante el cierre.") from exc
        finally:
            _busy.release()
