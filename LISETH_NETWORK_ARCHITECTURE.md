# LISETH Intelligence Network — Arquitectura Distribuida

**Versión de protocolo:** `1`  
**Paquete principal:** `app/network/` · **Router:** `app/routers/network_router.py` · **Estado:** `data/network.sqlite3` (SQLite WAL)

```mermaid
flowchart LR
    subgraph Hub["Hub Principal (PC de Santiago)"]
        AC["AutonomousCore\n(Supervisor único)"]
        IN["IntelligenceNetwork\n(app/network/hub.py)"]
        DBH[("network.sqlite3\nWAL")]
        AC --- IN
        IN --- DBH
    end

    subgraph Sec["Nodo Secundario (Portátil / Compute)"]
        NS["IntelligenceNetwork\n(node_mode=compute)"]
        DBN[("network.sqlite3\nWAL")]
        NS --- DBN
    end

    subgraph Mob["Cliente Móvil (Diseño)"]
        MC["PWA / App\n(sin privilegios ADMIN)"]
    end

    IN <-->|"Ed25519 mutuo + X25519/AES-256-GCM\n(local / private_http / Tailscale / WireGuard)"| NS
    MC -.->|"HTTPS / red privada\n(pendiente app nativa)"| IN
```

## Componentes

| Módulo | Responsabilidad |
| --- | --- |
| `store.py` | Persistencia aislada en `data/network.sqlite3` (17 tablas: identidad, nodos, pairing, sesiones, nonces, sync items/changelog/conflicts/outbox/cursors, tareas remotas, transferencias/bloques, workspaces/miembros/bloqueos, auditoría). |
| `security.py` | Identidad asimétrica Ed25519 + X25519 cifrada en reposo con AES-256-GCM (`app.core.crypto`), códigos de vinculación de un solo uso, firma canónica, defensa anti-replay, rate limit, rotación de `token_version` y revocación inmediata. |
| `transport.py` | Interfaz `TransportAdapter`: `LocalLoopbackTransport`, `HttpPrivateNetworkTransport` (TLS obligatorio fuera de loopback salvo `allow_insecure_private_http=true`) y `RelayTransportAdapter` (interfaz honesta pendiente de servidor externo). |
| `sync.py` | `UniversalSyncEngine` (delta incremental por `seq`, 11 políticas de conflicto, redacción de secretos, cola offline duradera) y `WorkspaceManager` (RBAC, aislamiento por usuario y bloqueos optimistas con TTL). |
| `transfer.py` | `SecureFileTransferManager` (bloques con `zlib` opcional, SHA-256 por bloque y total, reanudación, cancelación, versionado `_vN`, bloqueo de ejecutables y credenciales). |
| `distributed.py` | `ResourceManager` (`psutil`, preferencia de coste local) y `DistributedAgentNetwork` (solo herramientas tipadas permitidas, sin shell remota, prevención de ciclos de profundidad 3, cancelación e idempotencia). |
| `hub.py` | `IntelligenceNetwork`: coordina ciclo de vida, sonda real (`probe_node`), sincronización E2E (`sync_with_peer`) y snapshot de monitoreo sin datos ficticios. |

## Integración sin Duplicación

- No crea un segundo cerebro ni un segundo sistema de permisos locales: complementa `AutonomousCore` y reutiliza `app.core.crypto`, `app.core.workspaces`, `app.services.memory_service` (`contains_sensitive_secret` / `redact_secrets`), `app.services.code_analyzer` y `app.services.diagnostics_service`.
- Mantiene intactas las rutas `app/ops/*` y la separación por `HOST_ONLY_PREFIXES` en `app/main.py`.
