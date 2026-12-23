# SDK declarativo de operaciones locales · protocolo 1

El propietario consulta `GET /api/suite/work` y registra un manifiesto con `PUT /api/suite/work/skills`. El catálogo se limita a 64 entradas. Ejemplo de alta inactiva

```json
{"id":"resumen","version":1,"protocol":1,"description":"Informe de tareas","origin":"Equipo local","license":"Interna","operation":"report","dependencies":[],"enabled":false}
```

Para habilitar, envía la ficha completa con `version` superior y `enabled` en verdadero. Para deshabilitar, actualiza primero los dependientes. Se rechazan ciclos, versiones repetidas, dependencias ausentes, operaciones desconocidas y campos como `script`. La procedencia y licencia son declaraciones del registrante. No se valida la autoría mediante firmas. El registro se conserva en SQLite con un evento por cambio.

|Operación|Responsable declarado|Permiso derivado|Salida|
|---|---|---|---|
|scan|file|folder.read|scan@1|
|review|supervisor|project.read|review@1|
|report|task_manager|project.read|report@1|

La entrada siempre es `project@1`. Los alias usan implementaciones locales fijas, sin importar código de terceros. Los responsables sirven para atribución y el ejecutor valida el plan. Añadir una operación requiere código revisado, pruebas y actualización del protocolo. El catálogo de archivos SKILL.md sigue independiente. Pruebas de referencia en `test_project_contracts` y `test_project_workflow`.
