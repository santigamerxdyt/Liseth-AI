# Rendimiento y estabilidad

18 de diciembre de 2026 · Windows 11 Enterprise Insider Preview · Python 3.14.5 · LISETH 4.1.0 con correcciones locales

## Parada de emergencia

Se ejecutaron tres ensayos por variante con el mismo intérprete. Cada ensayo creó una base SQLite nueva y verificó el recuento inicial de 502 tareas. Se midió solo cancel_all_active con perf_counter, process_time y RSS del proceso al terminar. Se cambió únicamente scheduler.py entre la base 64058c1 y el candidato. Se descartó una medición exploratoria por reutilizar una base con tareas activas. Las seis bases finales devolvieron ok en PRAGMA integrity_check.

| Variante | Tareas canceladas por ensayo | Duración real en ms | Mediana en ms | CPU en ms por ensayo | RSS al terminar en MiB |
|---|---|---|---:|---|---|
| Base | 500 de 502 | 1414,15 / 2246,78 / 2037,62 | 2037,62 | 1390,62 / 2203,12 / 1421,88 | 42,12 / 42,26 / 43,79 |
| Corregida | 502 de 502 | 19,14 / 23,74 / 22,71 | 22,71 | 31,25 / 15,62 / 15,62 | 34,42 / 40,16 / 42,66 |

La mediana de esta operación bajó un 98,9 %. Se evitó la búsqueda paginada y la apertura de una transacción por tarea. Se conserva el historial de cada transición. Tres trabajadores en competencia obtuvieron una única reserva de tarea. Este ensayo mide la cola local, sin extrapolarlo al tiempo de respuesta de la aplicación completa.

## Resistencia

| Versión y duración | Muestras | Peticiones | Trabajos | Fallos | RSS inicial, final y máximo, MiB |
|---|---:|---:|---:|---:|---|
| [Referencia anterior, 15 s](reports/estabilidad-15s.json) | 9 | 27 | 9 | 0 | Máximo 125,49 |
| [Candidato de esta revisión, 90,1 s](reports/estabilidad-90s.json) | 13 | 39 | 13 | 0 | 129,75 / 130,13 / 132,33 |
| [Ejecución anterior en curso](reports/estabilidad-86400s.json), corte del 19 de diciembre a las 03:27:40 UTC | 319 | 957 | 319 | 0 | 125,38 / 47,47 en el corte / 126,63 |

La ejecución corta del candidato incluyó un ciclo de modelo, un máximo de 18 hilos y 7,5 s de intervalo máximo. Fue anterior a los últimos ajustes de la bóveda y la vista de borradores. La prueba de 24 horas pertenece al proceso iniciado a las 22:09:40 UTC del 18 de diciembre con una copia anterior. En el corte habían transcurrido 5 h 18 min. No prueba estabilidad continua de la revisión actual ni permite inferir una fuga o su ausencia.

## Consumo de IA, red y dispositivos

- La cola ensayada opera con tareas locales sin invocaciones de IA ni tokens facturables. Se probaron presupuestos, reducción de contexto y aislamiento de caché. Sin consumo en una cuenta real no se estima ahorro monetario.
- La interfaz conserva la referencia de una creación ambigua y evita doble envío simultáneo en la pestaña. El servidor valida la unicidad y el evento en SQLite. No hay medición de duplicados contra una red de pago externa.
- El diagnóstico consulta el sensor bajo demanda. No se conserva una suscripción abierta al cargar la página. La reproducción de las pruebas se silenció y se comprobó un solo flujo de voz en Edge.
- No se obtuvo telemetría de GPU. No estaban disponibles pynvml ni nvidia-smi. El tiempo de CPU de la tabla es del proceso, no un porcentaje global del equipo.

Para repetir la comprobación funcional de concurrencia ejecutar `.\.venv\Scripts\python.exe tools\verify_local.py --extended -k test_claim_is_exclusive_and_stop_covers_more_than_one_page`. Desde el 19 de diciembre cada ejecución reserva su propio archivo. Los [controles de calidad](QUALITY_GATES.md) incluyen la consulta de informes sin crear una ejecución.

## Continuidad del 18 al 19 de diciembre

La [copia del 18 de diciembre a las 22:39](reports/estabilidad-86400s-actual-20261218.json) llevaba 359 muestras, 1436 consultas, 359 tareas, 26 comprobaciones autónomas y 26 comprobaciones de SQLite sin fallos de muestra a las 09:17:09 del 19 de diciembre, hora local UTC−5. Acumuló dos interrupciones. La mayor alcanzó 15 879,51 s. La [copia más antigua](reports/estabilidad-86400s.json) también registró un intervalo de 15 876,87 s.

El registro de energía de Windows mostró entradas y salidas de suspensión a las 22:43:08 y 23:00:29, y de nuevo a las 23:01:19 y 03:25:05. Las dos instancias volvieron a generar muestras. Ambas quedan descartadas como evidencia de 24 horas seguidas. Los informes originales permanecen en sus rutas.

## Revisión del 19 de diciembre

La [prueba breve](reports/estabilidad-12s-revision-20261219.json) duró 12,2 segundos. Registró siete muestras, 28 consultas, siete trabajos de cola, dos verificaciones autónomas y dos de SQLite. El máximo de memoria del proceso fue de 139,21 MiB. La mayor latencia de solicitud alcanzó 236,06 ms y el mayor intervalo entre muestras fue de 2,81 s. La muestra que carga el modelo puede tardar más que las consultas ordinarias.

La [medición de 24 horas](reports/estabilidad-86400s-revision-20261219.json) de la instalación principal arrancó el 19 de diciembre a las 09:20:57 UTC−5. Ambas copias tienen la huella `84ce6c623f3951d54ffe231edf2ec16efd8e3d66a344856635dab6b061a9e2bd`. La prueba realiza cuatro consultas en proceso y una tarea de cola por minuto. También ejercita el agente de optimización y SQLite al inicio, aproximadamente cada 15 minutos y al cierre. Arranca y cierra el modelo local al inicio y al final. La memoria y la CPU corresponden al trabajador de Python, sin incluir el proceso transitorio del modelo ni las demás aplicaciones.

El informe contiene los contadores de fallos y recuperaciones, el intervalo máximo y los últimos intervalos que excedan el umbral de 120 s. El cierre previsto es el 20 de diciembre a las 09:20:57 UTC−5. Se requiere el resultado final para valorar la continuidad.
