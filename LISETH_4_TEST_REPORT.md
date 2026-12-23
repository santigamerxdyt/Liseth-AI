# Liseth 4 · Integración y pruebas del 19 de diciembre de 2026

## Actualización de Qwen posterior a la integración

Liseth superó **12/12 en el control final** de razonamiento redactado después de los ajustes. Las otras tres series se usaron para diagnosticar y corregir fallos. En la [comprobación por chat](reports/qwen-razonamiento-chat-20261220.json) se acertaron los 48 ejercicios seguidos en 84 llamadas. Se verificaron comparaciones, deducciones, descuentos y operaciones por pasos. Las respuestas incorrectas descartadas ya no dejan al proveedor en pausa. Pasaron 148 pruebas de Python y 23 de Node. Consulta los [resultados de cada primera ejecución y los límites](AGENT_EVALUATION_FRAMEWORK.md).

### Series anteriores

El 20 de diciembre, Qwen mantuvo **10/10** en la batería original y alcanzó **12/12** en los ejercicios adicionales de español y Python. Ambas series se repitieron tres veces con la misma versión. En la original bajó de 17 a 10 llamadas, de 4356 a 383 tokens y de 46,52 a 9,07 segundos de mediana por serie. Una pregunta se repite en otro modo de entrada. La [prueba del chat](reports/qwen-chat-ampliado-20261220.json) registra cada petición al modelo. Otras consultas pueden necesitar más intentos. Pasaron 96 pruebas seleccionadas de Python con avisos como errores y 23 de Node. El ensayo de 24 horas terminó correctamente con la versión anterior. Véanse la [comparación y los límites de la medición](AGENT_EVALUATION_FRAMEWORK.md).

## A · Arquitectura

Entrega incremental a partir de `974926a` en `codex/integracion-nfc-auditoria`. Se reutilizaron FastAPI, SQLite, Hermes, el motor de conversación, la personalidad persistente, los controles de voz, el libro de créditos y el monitor. Los proyectos tienen su propia base creada a demanda. Se conservan los datos, precios, dependencias y modelos de la instalación. El [diagnóstico y la priorización](LISETH_4_ROADMAP.md) identifican las decisiones anteriores a la implementación.

## B · Funciones disponibles

En la versión FastAPI, abre la pestaña **Proyectos**. Crea una ficha con tareas y objetivos, guarda y selecciona **Usar en chat**. Para una prueba sin archivos, selecciona revisar bloqueos y preparar informe. El análisis opcional requiere una carpeta autorizada. Se añadieron controles persistentes de cercanía, humor y nivel técnico. Consulta la [guía de proyectos](PROJECT_INTELLIGENCE.md).

## C · Inteligencia

Se corrigió la mezcla de respuestas simultáneas y el uso del proyecto del propietario en otras cuentas. Las notas, metas y tareas disponibles se delimitan por proyecto. Las reglas detectan señales de continuación y contradicciones sencillas e indican cuándo pedir datos. Se comprueban formato, referencias y estado del motor. El orden entre motores locales se puede adaptar a observaciones suficientes por intención. [Motor de contexto](LISETH_INTELLIGENCE_ENGINE.md) y [evaluación de agentes](AGENT_EVALUATION_FRAMEWORK.md).

## D · Automatización

Se puede simular un plan, dejarlo pendiente, aprobar o cancelar y consultar su resultado. El flujo de análisis identifica archivos cambiados y dependencias, la revisión detecta bloqueos y el informe devuelve próximas acciones. Los errores de paso controlados revierten el índice. El [SDK](SKILLS_SDK.md) admite manifiestos versionados de operaciones locales revisadas. El [ejecutor de flujos](WORKFLOW_ENGINE.md) limita repeticiones y cambios de plan.

## E · Producto comercial

El chat de cuenta usa su propia ruta. Se quitaron respuestas atribuidas a proveedores sin ejecución, ahorros de tokens sin medir y reutilización de respuestas fuera de contexto. El modo de reglas registra cero créditos. La IA externa requiere opción expresa y credencial de la cuenta. Hay una [guía de consumo](SAAS_PRODUCT_ARCHITECTURE.md) y una [API v1 de informes](API_DEVELOPER_GUIDE.md) local con cuota y revocación. No se hicieron pagos ni se modificaron planes.

## F · Seguridad y operación

Se bloquearon acciones fuera del contrato de agente y el acceso de cuentas comunes a controles del anfitrión. Las claves de informe nunca forman parte de la copia de proyectos recuperada. Las aprobaciones pendientes se cancelan al restaurar. [Gobernanza](SECURITY_GOVERNANCE.md), [observabilidad](OBSERVABILITY_GUIDE.md) y [recuperación](RELEASE_AND_RECOVERY.md).

## G · Rendimiento

En tres repeticiones por escenario con 100 archivos sintéticos, el tiempo mediano de análisis sin cambios bajó de 289,04 a 92,89 ms. Con un solo cambio se reutilizaron 99 entradas. La comparación se hizo entre dos versiones del índice nuevo. [Método y medidas](PERFORMANCE_BENCHMARKS.md).

## H · Investigación

Se conservaron los componentes que ya resolvían las necesidades locales. Se evaluaron búsqueda de texto, almacenamiento vectorial, ejecución distribuida, telemetría, reconocimiento, modelos locales, componentes web y tratamiento de PDF. [Decisiones, licencias, fuentes y límites](TECHNOLOGY_RESEARCH.md).

## I · Validación y fallos conocidos

|Ensayo|Resultado|Qué comprueba|
|---|---|---|
|Antes de los cambios|2 fallos reproducidos|Peticiones concurrentes con contextos distintos y herencia de un proyecto ajeno. Ambos casos pasaron tras la corrección.|
|Python aislado con avisos como errores|677 aprobados en 156,13 s y 3 separados para Windows|Regresión de la aplicación y el perfil persistente. El ajuste final de la interfaz de cuentas se volvió a validar por separado.|
|Edge sin interfaz y Git temporal|3 aprobados en 42,98 s|Dos escenarios del panel y el repositorio local. Incluye proyectos, aprobación, preferencias, NFC, voz simulada y una prueba con red sustituida para el chat de cuenta.|
|Segunda revisión de módulos relacionados con HTML|127 aprobados en 61,07 s|Se solapa con la prueba de Python y no se suma al total.|
|Node y revisión estática|23 aprobados, 307 archivos Python con sintaxis válida|Pyflakes sin avisos en app, dependencias compatibles y copias HTML sincronizadas.|
|Agentes|46/46 controles|Rutas y operaciones de componentes, límites de herramientas y delegación.|
|Modelos|Qwen 1/4, 3/4 y 4/4 en la batería inicial. Reglas 0/4 en esas referencias. Batería ampliada de Qwen de 8/10 a 10/10|Se verificaron por separado las respuestas del modelo asistido y la ruta del chat.|
|Voz sintética en Google sin Vosk|1 aprobado en 37,42 s|Tres respuestas y dos interrupciones. Sin micrófono físico, altavoces silenciados mediante SDL dummy.|
|Estabilidad de la instantánea anterior|24 horas continuas, 1441 muestras, 5764 solicitudes y 97 comprobaciones de integridad. Cero fallos, bloqueos o recuperaciones.|El [registro final de 24 horas](reports/estabilidad-86400s-revision-20261219.json) conserva la huella original. El ensayo utilizó audio simulado y proveedores de red desactivados.|

La [prueba de voz](reports/conversacion-google-20261220T004336Z-5591d9.json) provocó el primer corte de Qwen a un token. El reintento terminó normalmente con 23 tokens. Las órdenes de silencio detuvieron la reproducción en 930 y 1156 ms desde el último bloque de voz y devolvieron el motor a escucha. La respuesta final fue Paris. Se liberó la entrada y se quitó el permiso remoto. No se importaron Vosk ni aifc. Se enviaron cinco intervenciones sintéticas al servicio de reconocimiento. El [diagnóstico previo](reports/qwen-voz-diagnostico-20261219.json) reproduce un caso de repetición y límite de longitud. La primera incidencia histórica no registró el motivo exacto de terminación, así que la atribución sigue siendo probable.

Los controles del chat comercial comprobaron que cuatro respuestas de proveedor fallidas o incompletas no añadieron solicitudes liquidadas ni mensajes. Una respuesta simulada válida registró los once tokens informados y un crédito de prueba. La recuperación conservó intacta la base temporal de origen y rechazó una huella incorrecta y un destino ocupado. No quedaron pruebas automatizadas bloqueadas en los grupos ejecutados. Los servicios de pago y la acústica física no se ensayaron en esta entrega.

## J · Pendientes y dependencias

- La instalación de escritorio leerá los cambios al iniciar la nueva versión. Se mantuvieron los procesos en curso. El ensayo de 24 horas terminó con la versión anterior y no certifica las correcciones posteriores.
- La inferencia de texto abierto, las referencias y la interpretación de código requieren más pruebas. El índice es manual. Los alias de skills son declarativos. Las esperas y las aprobaciones no ofrecen un programador distribuido ni cancelación a mitad de ejecución.
- Las pruebas comerciales usan cuentas temporales y respuestas controladas. Quedan pendientes credenciales válidas de proveedor, conciliación de costes, pasarelas de pago, pruebas de concurrencia y revisión de privacidad antes de un despliegue público.
- Quedan fuera de esta entrega la medición fiable de GPU, cámaras y vídeo, la restauración integral de toda la instalación y una validación acústica presencial con esta versión. Revisar licencias de modelos y procesadores de PDF antes de distribuir.
- No se conectó Antigraviti, no se instaló software nuevo y no se programaron publicaciones, actualizaciones ni modificaciones autónomas de producción.

## K · Diez prioridades siguientes

1. Repetir en aislamiento el ensayo de resistencia con la nueva versión de razonamiento.
2. Introducir reservas de presupuesto y solicitudes idempotentes antes del envío a proveedores.
3. Probar varios clientes concurrentes por cuenta, rotación de sesión, cuotas, cobro duplicado y restauración de saldos.
4. Conservar las series de razonamiento como pruebas de regresión y reservar nuevos enunciados para medir la precisión fuera de los casos de ajuste.
5. Evaluar los agentes en tareas completas con verificación de los documentos resultantes.
6. Diseñar retención, exportación y eliminación controlada de datos de proyecto y copias cifradas de toda la instalación.
7. Comparar la búsqueda por texto de SQLite con las reglas actuales usando relevancia por proyecto y pruebas de privacidad.
8. Añadir un programador opcional con plazos, reanudación y cancelación cooperativa de tareas largas.
9. Medir reconocimiento, interrupciones y eco físico con consentimiento y condiciones acústicas documentadas.
10. Probar captura de métricas de GPU y análisis multimodal en hardware compatible con presupuestos de uso explícitos.
