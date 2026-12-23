# Vinculación de Dispositivos — LISETH Device Pairing

## Flujo Seguro de Un Solo Uso

```mermaid
sequenceDiagram
    participant Owner as Propietario (Hub)
    participant Hub as Hub /api/network
    participant New as Dispositivo Nuevo

    Owner->>Hub: POST /pairing/request
    Hub-->>Owner: Código XXXX-XXXX-XXXX + URI liseth-pair://v1 (TTL 300s, guardado como SHA-256)
    New->>Hub: POST /peer/pair/claim (código + Ed25519 pub + X25519 pub + capacidades)
    Note over Hub: Código pasa de 'issued' a 'pending' (no reutilizable)
    Hub-->>New: pending_owner_approval + claves públicas del Hub
    Owner->>Hub: POST /pairing/{code_id}/approve (permisos, workspaces, proyectos)
    Note over Hub: Estado 'consumed'; nodo registrado con token_version=1
    New->>Hub: POST /peer/ping (firmado con Ed25519)
    Hub-->>New: 200 OK (latencia y recursos reales)
```

## Propiedades de Seguridad

- **Entropía y vida limitada:** código de 12 caracteres sin ambigüedad (`ABCDEFGHJKLMNPQRSTUVWXYZ23456789`), almacenado únicamente como hash SHA-256, expiración configurable entre 60 s y 900 s (300 s por defecto).
- **Un solo uso:** cualquier intento posterior de reclamar el mismo código devuelve `403`.
- **Sin credenciales permanentes en el QR/código:** el código solo autoriza proponer una identidad pública; **nunca** otorga acceso hasta que el propietario aprueba manualmente.
- **Gestión del ciclo de vida:** `/nodes/{id}` permite renombrar, cambiar permisos/workspaces/proyectos/presupuesto, `pause`, `resume`, `disconnect`, `rotate` (`token_version + 1`), `revoke` (invalida sesiones y cancela tareas activas) y `delete`.
- **Nota sobre QR visual:** actualmente se genera la URI estructurada `liseth-pair://v1?...` en texto y huella verificable (`XXXX-XXXX-...`); la renderización gráfica en matriz PNG/SVG no incluye librería `qrcode` externa para evitar añadir dependencias.
