# Instalación de Nodos Secundarios — LISETH

## Modalidades Soportadas (`tools/install_node.py`)

| Modalidad (`--mode`) | Capacidades anunciadas | Caso de uso |
| --- | --- | --- |
| `full` | `core`, `memory`, `projects`, `compute`, `diagnostics`, `code_analysis`, `file_processing` | Ordenador secundario completo. |
| `compute` | Igual que `full` en rol `node` | Equipo dedicado a procesamiento y análisis. |
| `sync` | `core`, `memory`, `projects`, `sync`, `file_transfer` | Nodo de respaldo y sincronización. |
| `mobile_client` | `core`, `memory`, `projects`, `notifications`, `approvals` | Perfil lógico de cliente móvil sin privilegios admin. |
| `viewer` | `core`, `memory`, `projects` | Consulta de solo lectura. |

## Pasos

1. Comprobar compatibilidad sin crear archivos:
   ```powershell
   .\.venv\Scripts\python.exe tools\install_node.py --check-only
   ```
2. Generar identidad independiente del nodo secundario (nunca comparte claves con el hub):
   ```powershell
   .\.venv\Scripts\python.exe tools\install_node.py --mode compute --type laptop --name "Portatil-Santi" --data-dir "data_nodo_b"
   ```
3. En el hub principal, abrir **Centro de Control (`🩺`) → Red 2.0 → Emitir Código** (un solo uso, TTL 300 s).
4. Desde el nodo secundario, reclamar el código en `POST /api/network/peer/pair/claim` y aprobar manualmente en el hub.
5. Para aceptar conexiones privadas fuera de loopback (ej. sobre Tailscale o WireGuard), activar explícitamente `LISETH_NETWORK_ACCEPT_PEERS=true` **únicamente** en red privada confiable con HTTPS/TLS. Nunca exponer puertos administrativos a Internet público.
