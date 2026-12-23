# LISETH Intelligence Network — Auditoría de Arquitectura Actual (Fase 1)

**Fecha:** 2026-12-22  
**Repositorio:** `MI LISEHT` (candidata 5.0.0 beta en `app/`, `core/`, `app/ops/`, `app/autonomous/`)  
**Estado observado en disco:** Proceso de estabilidad 24h en curso sobre copia aislada (`reports/estabilidad-86400s-liseth5-20261222.json`, PID `8892`, puerto `52724`, `failedSamples=0`), preservado sin intervención.

---

## 1. Inventario de Componentes Existentes (Verificado en Código)

| Subsistema | Ubicación verificada | Dependencia del host | Reutilizable en red distribuida |
| --- | --- | --- | --- |
| **Servidor FastAPI / middleware** | `app/main.py` | Loopback `127.0.0.1` (`LOCAL_ONLY=true`) | Sí, añadiendo `/api/network/*` (propietario) y `/api/network/peer/*` (autenticación mutua Ed25519). |
| **Configuración y modo gestionado** | `app/config.py`, `app/ops/runtime.py` | DPAPI Windows / `.env` local | Sí; `runtime.py` se mantiene intacto (aisla perfiles `offline` a loopback). |
| **Autenticación y sesiones** | `app/core/auth.py` | Scrypt + HMAC-SHA256 (`liseth_session`) | Parcial: sirve para navegador/propietario, pero **no** provee identidad criptográfica asimétrica por dispositivo. |
| **Criptografía instalada** | `app/core/crypto.py`, `cryptography 48.0.0` | Local | Sí: AES-256-GCM ya existe; `cryptography` permite añadir Ed25519 + X25519 + HKDF-SHA256 sin nuevas dependencias. |
| **Base de datos principal y proyectos** | `data/jarvis.db`, `data/projects.sqlite3` (`app/core/database.py`, `app/services/projects.py`) | SQLite WAL en disco local | Sí: cada nodo mantiene su propio SQLite WAL. El estado de red se aísla en `data/network.sqlite3` para evitar colisiones con migraciones `app/ops/migrations.py`. |
| **Autonomous Core y Multiagente** | `app/autonomous/*` (supervisor, 10 agentes, DAG scheduler 9 estados) | Local (`data/jarvis.db`) | Sí: `IntelligenceNetwork` se conecta como extensión del supervisor único, nunca como segundo cerebro. |
| **Memoria inteligente** | `app/services/memory_service.py`, `app/autonomous/evolution.py` | SQLite local con redacción de secretos | Sí: se reutilizan `contains_sensitive_secret` y `redact_secrets` para impedir replicar credenciales. |
| **Proyectos y workflows** | `app/services/projects.py`, `app/services/workflows.py`, `app/routers/projects.py` | Local + `report_keys` solo lectura | Sí: los snapshots versionados sirven de base para continuidad entre equipos. |
| **SaaS multi-tenant** | `app/core/models.py`, `app/services/saas_service.py`, `app/routers/saas_router.py` | SQLAlchemy async (`FREE_ACCESS` desactiva `/api/saas/*`) | Separación por `user_id` preservada; la red añade aislamiento explícito por `workspace_id`, `owner_id` y `node_id`. |
| **Archivos y seguridad de rutas** | `app/core/workspaces.py`, `app/actions/file_processor.py`, `app/services/document_writer.py` | Sistema de archivos local | Sí: `workspace_path` y `WorkspaceScope` protegen cada transferencia entrante/saliente. |
| **Voz, audio y hardware** | `app/services/voice_engine.py`, `audio_manager.py`, `local_speech.py`, `nfc_hardware.py` | Ligados al hardware del PC | **Solo local**: no deben ejecutarse remotamente sobre un nodo sin hardware ni autorización. |
| **Sincronización actual** | `app/services/git_sync_service.py` | Git local → `origin` | Insuficiente para datos en vivo: sincroniza código del repo, **no** sesiones, memoria selectiva, tareas ni dispositivos. |
| **Notificaciones** | `app/routers/notifications_router.py`, `telegram_service.py`, `NotificationManager` | Local / Telegram opcional | Parcial: falta enrutamiento y correlación entre nodos. |
| **Red privada / relay / móvil** | *No existente* | — | **Brecha principal**: no hay pairing de dispositivos, ni transporte mutuo cifrado, ni sync incremental, ni ejecución remota. |

---

## 2. Qué Debe Sincronizarse vs Qué Debe Permanecer Local

- **Sincronizable (selectivo, *opt-in*, con permisos y redacción de secretos):** preferencias, memoria `shared_workspace`/`owner_personal`/`project`, conversaciones seleccionadas, metadatos y estados de proyectos, objetivos, tareas, metadatos de agentes/skills, configuraciones permitidas y archivos explícitamente elegidos.
- **Estrictamente local (nunca sincronizar):** `.env`, `config/api_keys.json`, `tokens/`, `.session_secret`, `secrets.dpapi`, claves privadas Ed25519/X25519 del nodo, `data/jarvis.db` crudo, cachés de modelos (`*.gguf`, Vosk), credenciales OAuth/Stripe/Telegram, hardware de audio/NFC y carpetas personales fuera de `LISETH_WORKSPACE_ROOTS`.

---

## 3. Problemas y Riesgos Identificados que Justifican la Arquitectura Distribuida

1. **Punto único y bloqueo en un solo equipo:** sin registro de nodos ni cola offline, un segundo ordenador o móvil no puede retomar proyectos ni aprobar tareas sin exponer la consola completa del PC principal.
2. **Riesgo de autenticación débil si se expone HTTP simple:** `LOCAL_ONLY` protege hoy por IP de loopback; exponer el puerto directamente a LAN/Internet violaría confianza cero.
3. **Concurrencia, duplicación y conflictos de versiones:** `git_sync_service.py` no maneja conflictos de entidades (memorias, tareas completadas, permisos). Usar "último cambio gana" global borraría memorias o reactivaría tareas ya terminadas.
4. **Costes y dependencias:** no se requiere servidor central en la nube para pruebas locales/LAN/VPN privada. Usar `cryptography 48.0.0`, `httpx 0.28.1`, `fastapi 0.143.0` y SQLite WAL evita añadir dependencias pesadas o facturas recurrentes.
5. **Hardware ausente y clientes móviles:** no hay SDK móvil compilado ni servidor relay público ni hardware Tailscale/WireGuard verificado dentro del entorno de pruebas; se documentarán honestamente como capas externas/pendientes.

---

## 4. Evaluación Técnica de Tecnologías de Red Privada

| Opción | Licencia / Coste | Ventajas | Limitaciones | Uso en LISETH |
| --- | --- | --- | --- | --- |
| **Loopback / LAN privada (HTTP + Ed25519 + X25519/AES-GCM)** | Integrada (`httpx`, `cryptography`) · \$0 | Cero dependencias externas, sin Internet, baja latencia. | No atraviesa NAT sin red superpuesta. | Transporte predeterminado (`local` / `private_http`). |
| **Tailscale (overlay WireGuard)** | Cliente BSD-3 / plano de control SaaS (plan gratuito limitado) | Atraviesa NAT, cifrado WireGuard, fácil onboarding. | Requiere cuenta/instalación externa y servicio tercero (o Headscale). | Compatible como capa de red bajo `private_http` (no obligatoria). |
| **Headscale + WireGuard** | BSD-3 / GPL-2.0 · autoalojado | Control total sin SaaS comercial. | Requiere VPS con IP pública y mantenimiento TLS. | Recomendado para despliegue privado multi-sede. |
| **Relay propio HTTPS/WSS** | N/A (a desplegar) | Relevo cifrado E2E cuando no hay ruta directa. | Añade latencia y coste de servidor; requiere disponibilidad. | Interfaz `RelayTransportAdapter` lista (desactivada hasta configurar). |

**Decisión de arquitectura:** implementar transporte intercambiable (`TransportAdapter`) con firma mutua Ed25519 y cifrado de carga E2E (X25519 + HKDF-SHA256 + AES-256-GCM) en la capa de aplicación, independiente del túnel de red subyacente. Por defecto, `LOCAL_ONLY` permanece activo y no se expone ningún puerto administrativo a Internet público.
