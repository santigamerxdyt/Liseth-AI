"""Read-only assessment of isolated runs, including pre-heartbeat reports."""
import argparse
import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import sys


def _stamp(data, name):
    value = datetime.datetime.fromisoformat(data[name])
    if value.tzinfo is None:
        raise ValueError("El instante debe incluir la zona horaria.")
    return value


def _observed_period(data, duration, interval):
    try:
        start = _stamp(data, "started")
        end = _stamp(data, "expectedEndUtc")
        updated = _stamp(data, "updated")
        backup_date = datetime.date.fromisoformat(data["verifiedBackupDateUtc"])
        elapsed = data["elapsedSeconds"]
        continuous = data["continuousSeconds"]
        return (abs((end - start).total_seconds() - duration) < .1
                and (updated - start).total_seconds() >= duration - 1
                and duration <= continuous <= elapsed <= duration + max(45, 2 * interval)
                and start.astimezone(datetime.timezone.utc).date() <= backup_date
                <= updated.astimezone(datetime.timezone.utc).date())
    except (ValueError, KeyError, TypeError, OverflowError):
        return False


def installed_evidence(data, duration, interval):
    """The installed runner measures five HTTP requests per cycle, plus two for the fixture."""
    if duration < 10 or not math.isfinite(interval) or not 2 <= interval <= 60:
        return False
    samples = data.get("samples", 0)
    checks = data.get("integrityChecks", 0)
    backup = data.get("backupChecks", 0)
    if not all(type(value) is int for value in (samples, checks, backup)):
        return False
    if not all(isinstance(data.get(key), str) and re.fullmatch("[a-f0-9]{64}", data[key])
               for key in ("snapshotSha256", "monitorSha256")):
        return False
    # Some jitter is expected. Missing cycles and clock discontinuities remain visible.
    return (data.get("shutdownVerified") is True and data.get("failedSamples") == 0
            and data.get("audio") == "dummy" and data.get("networkProviders") is False
            and not data.get("errors") and not data.get("fatal") and not data.get("gaps")
            and 0 < data.get("maxGapSeconds", 0) <= max(45, interval * 2)
            and _observed_period(data, duration, interval)
            and samples >= max(2, math.ceil(.95 * duration / interval))
            and data.get("requests") == 5 * samples + 2 and data.get("chatTurns") == samples
            and data.get("inventoryChecks") == checks and max(2, duration // 1020) <= checks <= samples
            and max(1, checks - 1) <= backup <= checks)


def assess(data, now):
    state = data["status"]
    duration = int(data["durationRequested"])
    interval = float(data.get("intervalSeconds", min(60, max(2, duration / 12))))
    interrupted = data.get("blockers", 0) or data.get("maxGapSeconds", 0) > max(45, 2 * interval)
    if state in ("starting", "running"):
        if not data.get("updated"):
            return "SIN FECHA DE ACTUALIZACIÓN"
        age = (now - datetime.datetime.fromisoformat(data["updated"])).total_seconds()
        if age > max(180, 3 * interval) or age < -60:
            return "SIN ACTUALIZACIÓN RECIENTE"
        if data.get("failedSamples"):
            return "EN CURSO CON FALLOS"
        if interrupted:
            return "EN CURSO CON INTERRUPCIONES"
        return "INICIANDO" if state == "starting" else "EN CURSO"
    if state == "failed" or data.get("failedSamples"):
        return "FALLIDA"
    if state == "interrupted" or interrupted:
        return "INTERRUMPIDA"
    if data.get("kind") == "installed-http-v1":
        if state == "passed" and installed_evidence(data, duration, interval):
            return "APROBADA"
        return "EVIDENCIA INCOMPLETA"
    samples = data.get("samples", 0)
    if (state != "passed" or duration <= 0 or data.get("elapsedSeconds", 0) < duration
            or samples * max(45, 2 * interval) < duration
            or samples < 2 or data.get("jobs") != samples or data.get("failedSamples") != 0
            or data.get("maxGapSeconds", 0) <= 0 or data.get("requests", 0) < 3 * samples):
        return "EVIDENCIA INCOMPLETA"
    if data.get("snapshotSha256") and (
            data["requests"] != 4 * samples or data.get("integrityChecks", 0) < 2
            or data.get("autonomousJobs") != data["integrityChecks"]):
        return "EVIDENCIA INCOMPLETA"
    return "APROBADA"


def _count(number, singular, plural):
    return f"{number} {singular if number == 1 else plural}"


def describe(data, now):
    state = assess(data, now)
    info = ""
    if data.get("kind") == "installed-http-v1":
        seconds = int(data.get("continuousSeconds", data.get("elapsedSeconds", 0)))
        info = (f"Liseth {data['version']} | tramo continuo {seconds // 3600:02d} h {(seconds % 3600) // 60:02d} min | "
                f"{_count(data.get('requests', 0), 'solicitud', 'solicitudes')} | "
                f"{_count(data.get('chatTurns', 0), 'turno', 'turnos')} | "
                f"{_count(data.get('backupChecks', 0), 'control de copia', 'controles de copia')} | "
                f"{data.get('rssMiB', 0)} MiB | ")
        if data.get("priorWindows"):
            info += _count(len(data["priorWindows"]), "tramo previo interrumpido", "tramos previos interrumpidos") + " | "
        if data.get("expectedEndUtc") and state.startswith("EN CURSO"):
            end = datetime.datetime.fromisoformat(data["expectedEndUtc"]).astimezone()
            info += f"fin previsto {end:%Y-%m-%d %H:%M:%S %z} | "
    stamp = _stamp(data, "updated").astimezone().strftime("%Y-%m-%d %H:%M:%S %z") if data.get("updated") else "sin fecha"
    return (f"{state} | {info}{_count(data.get('samples', 0), 'muestra', 'muestras')} | "
            f"{_count(data.get('failedSamples', 0), 'fallo', 'fallos')} | "
            f"intervalo máximo {data.get('maxGapSeconds', 0)} s | última lectura {stamp}")


def matches_artifact(data, package, now):
    """Only the exact ZIP observed over a complete day can satisfy this optional check."""
    if (data.get("kind") != "installed-http-v1" or data.get("durationRequested") != 86400
            or assess(data, now) != "APROBADA" or _stamp(data, "updated") > now + datetime.timedelta(seconds=60)):
        return False
    with package.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == data["snapshotSha256"]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Estado de las pruebas de estabilidad de Liseth")
    parser.add_argument("--installed-24h", action="store_true", help="Última prueba de 24 h de Liseth instalada.")
    parser.add_argument("--require-pass", type=Path, metavar="ZIP",
                        help="Exigir 24 horas aprobadas y que la huella coincida con este ZIP local.")
    args = parser.parse_args(argv)
    if args.require_pass:
        args.installed_24h = True
    folder = Path(__file__).resolve().parents[1] / "reports"
    pattern = "estabilidad-86400s-liseth5-*.json" if args.installed_24h else "estabilidad-*s*.json"
    paths = sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    if args.installed_24h:
        paths = paths[:1]
    if not paths:
        print("Sin informes de estabilidad.")
        return 1
    now = datetime.datetime.now(datetime.timezone.utc)
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            print(f"{path.name} | {describe(data, now)}")
            if args.require_pass:
                if not matches_artifact(data, args.require_pass, now):
                    print("No se acreditan 24 horas continuas para este paquete.")
                    return 2
                print("Prueba aprobada y huella del paquete verificada.")
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            if args.require_pass:
                print("No se pudo comprobar el informe o el paquete.")
                return 2
            print(f"{path.name} | INFORME ILEGIBLE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
