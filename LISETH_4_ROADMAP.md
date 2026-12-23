# LISETH 4 · Hoja de ruta y diagnóstico de evolución

## A · Punto de partida verificado el 19 de diciembre

La rama local de integración partió de `974926a`. La comparación de 312 archivos de la aplicación, pruebas, herramientas y panel con la instalación dio cero diferencias. Hay 90 archivos Python de servicios y 18 de rutas contando sus inicializadores. Se conservan FastAPI, SQLite, la cola, los ocho perfiles de Hermes, las herramientas de documentos, la voz y la interfaz. La aplicación de escritorio dispone de pruebas de aceptación. La comercialización multiusuario sigue condicionada a verificar separación de datos y liquidaciones. Los resultados del escritorio no certifican un servicio SaaS público.

## Evidencia previa a los cambios

En una copia temporal con datos sintéticos, los dos casos iniciales de `test/test_evolution.py` fallaron en 9,87 s. En cuatro consultas concurrentes con la misma frase y contextos rojo, azul, verde y rojo, la segunda recibió rojo. `BrainRouter` agrupaba por frase, modo, modelo forzado y número de turnos. Además, `SoulService` incluyó el proyecto del propietario en la instrucción de otra cuenta. El chat consultaba notas por el proyecto indicado y recuerdos por el de personalidad. Estas observaciones justifican intervenir antes de ampliar la memoria.

El chat comercial reservaba créditos antes de responder y preparaba una atribución de modelo incluso sin respuesta del proveedor. La caché omitía la conversación. `WorkspaceSentinel` ya revisa marcas de tiempo, pero conserva el índice en memoria y recorre el árbol. `RoutineEngine` ofrece tres rutinas fijas. El catálogo de archivos SKILL.md no prueba que una herramienta se haya ejecutado. La selección de modelos tenía clasificación y espera tras fallos, sin comparar respuestas contra referencias versionadas.

## Prioridad de la entrega

Escala ordinal de 1 a 5. En las cuatro primeras columnas 5 significa beneficio alto. En las dos últimas indica dificultad o riesgo alto. Son juicios técnicos, no mediciones económicas.

| Cambio | Función | Inteligencia | Estabilidad | Economía | Dificultad | Riesgo | Depende de |
|---|---:|---:|---:|---:|---:|---:|---|
| Separar sesiones, proyectos y credenciales |5|5|5|4|3|5|Autenticación y enrutador|
| Contexto, conflictos y continuidad |5|5|4|4|3|3|Memoria y selección de proyecto|
| Medir agentes y modelos |4|5|4|4|3|2|Casos independientes|
| Proyectos e índice selectivo |5|4|4|4|3|3|Rutas autorizadas|
| Extensiones y flujos acotados |5|4|4|4|4|4|Permisos y registro de proyectos|
| Cuotas y atribución comercial |5|2|5|5|4|5|Transacciones y planes|
| API de lectura limitada |4|2|4|3|3|4|Permisos por proyecto|
| Seguimiento y recuperación |4|3|5|4|3|3|Contadores y copias verificadas|

Cada etapa se valida en una copia desechable antes de integrar. El [ensayo de 24 horas](reports/estabilidad-86400s-revision-20261219.json) concluyó sin fallos en la versión anterior. El [informe de entrega](LISETH_4_TEST_REPORT.md) separa sus resultados de las verificaciones posteriores del modelo y del chat.
