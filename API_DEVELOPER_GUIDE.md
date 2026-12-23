# API de informes v1

Disponible en el servidor local de Liseth. Solo se acepta conexión directa por loopback. No publiques esta ruta a través de un proxy. El [esquema APIKeyHeader de FastAPI](https://fastapi.tiangolo.com/reference/security/) extrae la cabecera. Liseth valida vigencia, permiso y consumo en SQLite. Se sigue la [guía REST de OWASP](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html) para mantener las claves fuera de la URL y limitar las consultas.

## Administración local

Con una sesión de propietario en `/api/suite/work` crea una clave mediante `POST /keys`. Envía por ejemplo `{"project":"Boletín","hours":24,"quota":100}`. El proyecto debe existir. Se admiten de 1 a 720 horas y de 1 a 10000 consultas totales. La respuesta contiene `id`, `key`, `expires` en segundos Unix, `scope` y `quota`. Guarda la clave en un almacén de secretos. Se entrega una vez y se persiste su resumen SHA-256. `GET /keys` permite revisar el contador y `DELETE /keys/{id}` revocar. En modo gratuito el control de propietario se basa en la confianza en el equipo local. Usa acceso autenticado en equipos compartidos.

## Cliente de lectura

```python
import json, os
from urllib.request import Request, urlopen

url = os.environ["LISETH_LOCAL_ORIGIN"] + "/api/v1/project-report"
req = Request(url, headers={"X-Liseth-Key": os.environ["LISETH_REPORT_KEY"]})
with urlopen(req, timeout=5) as response:
    metrics = json.load(response)
```

Configura el origen con la dirección local exacta del servidor. El alcance único `project.report:read` queda fijado al proyecto de la clave. La respuesta incluye versión, revisión, estado, cantidad de archivos, archivos inválidos, tareas, acciones disponibles y consultas restantes. No admite comandos, rutas de archivos ni selección de otra cuenta. Se permiten diez lecturas por minuto natural y por clave hasta consumir la cuota. Las lecturas aceptadas registran hora e identificador. Los estados 401, 403, 404, 422 y 429 indican clave inválida, acceso denegado, recurso ausente, datos incorrectos y límite alcanzado respectivamente. Ver `test_project_key_scope`.
