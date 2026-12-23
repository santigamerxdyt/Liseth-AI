# Transferencia Segura de Archivos — LISETH Secure File Transfer

## Características Implementadas (`app/network/transfer.py`)

- **Bloques reanudables (`chunk_size` configurable, 256 KiB por defecto):** cada bloque se guarda en `data/network_transfers/<id>/<idx>.part` y se valida con SHA-256 individual.
- **Compresión opcional (`zlib`):** reduce ancho de banda cuando resulta conveniente.
- **Verificación estricta antes de confirmar:** `finalize()` concatena los bloques, recalcula SHA-256 y tamaño exacto y únicamente tras coincidir ejecuta `os.replace` hacia `archivos_creados/red_recibidos/<workspace>/`. Si falla, descarta el `.tmp` y marca `failed`.
- **Estados explícitos:** `pending`, `in_progress`, `interrupted`, `verifying`, `completed`, `failed`, `cancelled`.
- **Defensas de ruta y contenido:** sanitización de traversal (`../../`), protección de nombres reservados de Windows, bloqueo de ejecutables y archivos de credenciales (`.exe`, `.bat`, `.ps1`, `.dll`, `.env`, `.pem`, `.key`, `.db`, `.sqlite`) y versionado `_vN` sin sobrescribir archivos sin aprobación explícita.
