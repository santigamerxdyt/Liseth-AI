# Proyectos y contexto de trabajo

La pestaña requiere el servidor FastAPI de Liseth. La apertura directa del HTML y el servidor auxiliar de Node no ofrecen la API de proyectos.

En la pestaña **Proyectos** crea un espacio, añade objetivos y una tarea por línea. Marca una tarea terminada con `[x] ` y guarda. **Usar en chat** abre un turno separado al cambiar de proyecto. Con el historial activado, la asociación queda en los metadatos del navegador. El historial general del servidor se excluye en ese modo. Las conversaciones antiguas sin asociación se abren sin proyecto. El chat recupera objetivos y tareas disponibles de proyectos activos y notas autorizadas. El índice de archivos no envía sus contenidos al proveedor.

El propietario puede guardar por `PUT /api/suite/work/projects` la ficha completa. Para editar, conserva la revisión y todos los campos editables. Ejemplo inicial

```json
{"name":"Boletín","goals":["Publicar el viernes"],"tasks":[{"title":"Revisar"},{"title":"Publicar","after":["Revisar"],"agent":"task_manager"}],"status":"active"}
```

`GET /api/suite/work/projects/Bolet%C3%ADn` devuelve proyecto, informe, últimos eventos y ejecuciones. Una revisión atrasada devuelve 409. Los estados son `active`, `paused` y `done`. La API permite fechas ISO, descripción, decisiones y problemas. Las dependencias deben existir y carecer de ciclos. La versión actual permite archivar como terminado, sin borrado irreversible.

La carpeta opcional debe estar dentro de archivos creados, cargas o raíces aprobadas en `LISETH_WORKSPACE_ROOTS`. El flujo manual comprueba límites y exclusiones, descarta enlaces y entradas ocultas y analiza texto, imports Python, sintaxis Python y JSON y marcas TODO. Limita cada lectura a 512 KiB, el lote a 16 MiB y la enumeración a 3000 entradas y 500 archivos. La segunda revisión compara fecha, tamaño e identificador. Un reemplazo que conserve esas marcas puede pasar inadvertido. Para forzar una relectura, desvincula, guarda y vuelve a vincular la carpeta. Los imports indican posibles afectados, sin resolver módulos dinámicos. No hay vigilancia residente. Véase `test/test_projects.py`.
