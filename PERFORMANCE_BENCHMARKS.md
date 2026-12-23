# Mediciones de rendimiento

El 19 de diciembre de 2026 se comparó el mismo flujo de análisis e informe en dos procesos de prioridad reducida, con datos sintéticos en directorios temporales. Cada serie usó tres proyectos y 100 archivos Python de unas 240 líneas. Se revisó el lote, se repitió sin cambios y se añadió una línea a un solo archivo. La primera versión resolvía las raíces de configuración por cada entrada. La segunda las resolvía por operación, conservando la validación individual de cada ruta.

|Escenario|Mediana previa|Mediana posterior|Reducción observada|Contenido leído en la primera serie posterior|
|---|---:|---:|---:|---:|
|Índice inicial|576,25 ms|368,96 ms|36,0 %|289 000 bytes|
|Sin cambios|289,04 ms|92,89 ms|67,9 %|0 bytes|
|Un cambio|281,43 ms|92,77 ms|67,0 %|2 898 bytes|

[Mediciones individuales de duración, CPU, RSS y lectura](reports/project-benchmark-20261220T003413Z.json). Las lecturas excluyen metadatos y operaciones SQLite. Los tiempos incluyen transacción e informe. Los valores no predicen otras máquinas, directorios con mucha actividad ni escaneos en paralelo. La comparación mide dos versiones del nuevo índice. No existía una operación equivalente en la base inicial.

La prueba de concurrencia inicialmente devolvía un contexto incorrecto. Después, cuatro consultas con tres contextos distintos generan tres invocaciones y cuatro respuestas correctas. La mejora es de aislamiento. Las mediciones de modelos están en [la evaluación](AGENT_EVALUATION_FRAMEWORK.md). Solo el cálculo exacto probado evita una consulta de inferencia. No se proyectan ahorros mensuales ni una mejora de precisión general.
