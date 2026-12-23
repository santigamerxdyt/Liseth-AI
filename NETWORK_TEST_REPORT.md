# Informe de Pruebas — LISETH Intelligence Network (Fases 20 y 21)

**Fecha:** 2026-12-22  
**Entorno:** Windows 11, Python 3.14.5 (`.venv`), Node.js v24.15.0, `cryptography 48.0.0`, `httpx 0.28.1`, `fastapi 0.143.0`, `uvicorn 0.54.0`.

## 1. Resultados Verificados (Después de la Última Edición)

| Prueba / Verificación | Alcance real | Resultado | Estado |
| --- | --- | --- | --- |
| `pytest test/test_intelligence_network.py -v` | 2 servidores Uvicorn reales en `127.0.0.1` con SQLite aislados e identidades Ed25519/X25519 independientes: pairing un solo uso, probe, anti-replay, rotación `token_version`, revocación inmediata, sync E2E X25519+HKDF+AES-256-GCM, bloqueo de secretos, aislamiento `device_local`, conflictos/resolución manual, outbox offline, tarea monotónica, autoridad hub, transferencias por bloques `zlib`+SHA-256 con reanudación/corrupción/no sobrescritura/traversal/`.exe`, agentes tipados distribuidos, bloqueo de shell y ciclos, cancelación, aislamiento de workspaces/bloqueos, restricciones móviles, TLS/relay honesto, guardias `app.main.app` (`401` sin auth/firma, `200` propietario) y paridad HTML | **5 passed, 0 failed** (13.81s) | **APROBADA** |
| `tools/quality_gate.py` | Sintaxis AST (348 archivos Python), `pyflakes app` (**0 avisos**), `pip check` sin conflictos, `sync_jarvis_html.py --check`, ausencia de marcadores simulados NFC, integridad `package-lock.json`, `node --check server.js`, `node --test test/suite.js` (**23/23**) | Código `0` | **APROBADA** |
| `pytest test/test_3d_avatar_and_new_modules.py test/test_accessibility_and_ui.py -q` | Handlers `onclick` del HUD (`Red 2.0` incluido), accesibilidad y paridad byte a byte de HTML | **19 passed, 0 failed** (3.45s) | **APROBADA** |
| `tools/verify_local.py` (14 suites aisladas con `FREE_ACCESS=False`) | Aceptación offline completa incluyendo `test_autonomous_core` y `test_intelligence_network` | **118 passed, 0 failed** (118.24s) | **APROBADA** |
| `tools/install_node.py --check-only` | Validación de compatibilidad Python y dependencias para nodos secundarios | `all_required_present: true`, `protocol_version: 1` | **APROBADA** |
| Sonda HTTP en vivo (`run.py --no-browser --port 18769`) | `GET /health`, `/api/network/status`, `/monitor`, `/identity` (`private_exposed=False`), `/nodes`, `/workspaces`, `/transfers`, `/tasks`, `/audit` (`200 OK`, `nodes=0` reales) + `POST /api/network/peer/ping` sin firma (`401`) | Código `0` | **APROBADA** |

## 2. Hallazgo Corregido Durante las Pruebas

- En `app/network/security.py`, `verify_signed_request` y `claim_pairing_code` invocaban `self.store.log_audit(...)` dentro de un bloque `with self.store.connect() as conn:` tras iniciar una transacción de escritura (`DELETE FROM net_nonces`), provocando `sqlite3.OperationalError: database is locked` al dispararse un `replay` concurrente entre los dos servidores HTTP reales. Se corrigió moviendo siempre `log_audit` fuera de la conexión SQLite abierta.

## 3. Pruebas No Ejecutadas / Bloqueadas / Pendientes de Entorno

| Escenario | Motivo honesto | Estado |
| --- | --- | --- |
| Comunicación física entre 2 ordenadores distintos (LAN/WAN/Tailscale/WireGuard) | Este entorno dispone únicamente de una máquina Windows local; se probaron 2 procesos Uvicorn reales sobre loopback (`127.0.0.1`), no 2 equipos físicos separados. | **PENDIENTE DE HARDWARE** |
| Transporte `relay` E2E entre NATs distintos | Requiere desplegar un servidor relay externo con TLS; la interfaz `RelayTransportAdapter` informa honestamente que no está configurada. | **PENDIENTE DE SERVICIO EXTERNO** |
| App móvil nativa Android/iOS y push FCM/APNs | Requiere compilación con Android Studio / Xcode y credenciales FCM/APNs. | **NO IMPLEMENTADA / PENDIENTE DE HARDWARE Y CREDENCIALES** |
| `tools/verify_local.py --extended` completo tras esta adición | No se re-ejecutó la pasada extendida de 610+ pruebas en esta sesión (solo las 14 suites críticas de `verify_local.py`, `quality_gate.py`, UI/onclick y las pruebas reales de dos nodos). | **NO EJECUTADA** |
| Ensayo 24h en curso de Liseth 5.0 (`reports/estabilidad-86400s-liseth5-20261222.json`, PID `8892`) | Pertenece a una copia aislada previa (24 muestras, `failedSamples=0` al momento de lectura); no incluye aún `app/network/`. | **EN CURSO (AISLADO)** |
