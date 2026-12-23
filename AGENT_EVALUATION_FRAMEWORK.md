# Evaluación de agentes y modelos

## Prueba de razonamiento en español del 20 de diciembre de 2026

**Resultado independiente del control final, 12 aciertos en 12 ejercicios.** Se redactó después de cerrar los ajustes y se ejecutó sin cambiar el adaptador entre la evaluación directa y la prueba del chat. Los doce enunciados de [control](test/qwen_reasoning_control.json) incluyen dos pares en los que cambiar una premisa invierte la conclusión. También hay problemas de orden, inventario, reparto, cambio, descuento, duración, operaciones y lectura de Python.

La primera ejecución de cada serie se hizo en un momento diferente. Las tres primeras se convirtieron en pruebas de regresión al usar sus errores para corregir el adaptador. Los 48 enunciados son distintos entre sí y de las dos baterías anteriores. El verificador compara las preguntas normalizadas, exige doce por serie y conserva la huella del archivo de ejercicios en cada informe.

|Serie|Primera ejecución directa|Con el código final|Llamadas finales|Tokens finales|Duración final|
|---|---:|---:|---:|---:|---:|
|[Diagnóstico](test/qwen_reasoning_cases.json)|[5/12](reports/evaluation-20261220T152903Z-32e330.json)|[12/12](reports/evaluation-20261220T154236Z-f10ae6.json)|20|735|12,56 s|
|[Reserva inicial](test/qwen_reasoning_cases.json)|[10/12](reports/evaluation-20261220T153439Z-cbed14.json)|[12/12](reports/evaluation-20261220T154253Z-34a33e.json)|23|878|14,23 s|
|[Nuevas variantes](test/qwen_reasoning_unseen.json)|[10/12](reports/evaluation-20261220T153829Z-d48fb6.json)|[12/12](reports/evaluation-20261220T154312Z-ea3cc5.json)|21|769|13,29 s|
|[Control final](test/qwen_reasoning_control.json)|[12/12](reports/evaluation-20261220T154127Z-7cc940.json)|Misma ejecución|20|709|12,10 s|

Las cuatro ejecuciones directas de la tabla suman 84 peticiones al servidor de Qwen y 3091 tokens. Procesar algunos cálculos por pasos requiere más de una llamada. La [serie original](reports/evaluation-20261220T154209Z-8d9b16.json) conservó 10/10 con diez llamadas y 383 tokens. La [ampliación anterior](reports/evaluation-20261220T154220Z-af29c4.json) mantuvo 12/12 con doce llamadas y 660 tokens. Los seis informes de esta comparación comparten la misma huella de código y pruebas. Después se corrigió el reconocimiento de plurales que cambian de acento, como «delfín» y «delfines». La verificación de los 48 casos por chat incluye ese cambio. Los tiempos corresponden a copias locales de prioridad reducida e incluyen el arranque del modelo.

### Qué se corrigió

- En la serie inicial fallaban el puesto intermedio de una carrera, inventario, cambio, reparto, duración y dos expresiones con varias operaciones. En el reparto, Qwen añadió la unidad pese a pedirse solo el número. Ahora se comprueba cada respuesta intermedia antes de pasarla a la siguiente operación. Los fragmentos de Python se analizan sin ejecutarlos.
- En la reserva fallaban una exclusión entre categorías y un descuento. El adaptador convierte porcentajes exactos a fracciones y pide a Qwen calcular el ahorro y restarlo.
- En las nuevas variantes, el modelo rechazó una inclusión válida y aceptó una relación imposible. Para dos premisas enlazadas se usan símbolos de pertenencia y se conserva el cuantificador original. La comprobación posterior rechaza las conclusiones que contradicen las premisas.
- Dos errores seguidos de validación activaban la espera de recuperación del proveedor. En el primer ensayo de chat con la tercera serie se omitieron ocho consultas a Qwen y solo pasaron dos. Tras la corrección, el rechazo de una respuesta afecta a ese turno y se registra su consumo. Las desconexiones mantienen la espera de recuperación.

### Verificación en el chat de Liseth

La [prueba de la ruta de chat](reports/qwen-razonamiento-chat-20261220.json) utilizó un cliente de FastAPI con Qwen local forzado, una base temporal y conversaciones independientes para cada pregunta. Los 48 ejercicios se ejecutaron seguidos en un único proceso. **El chat acertó 48/48** con 84 llamadas, 3091 tokens y 53,50 segundos acumulados. En la primera ejecución de cada grupo obtuvo respectivamente 3/12, 10/12, 2/12 y 12/12. Tras la corrección de los plurales también pasaron 148 pruebas seleccionadas de Python con las advertencias como errores y 23 de Node.

El [ensayo de estabilidad anterior](reports/estabilidad-86400s-revision-20261219.json) completó 24 horas continuas, 1441 muestras y 5764 solicitudes. No se registraron fallos, bloqueos, recuperaciones ni huecos de muestreo. Esta medición corresponde a otra versión.

### Alcance y reproducción

Se evaluó Qwen2.5-0.5B-Instruct Q4_K_M con la preparación de consultas de Liseth. Los pesos del modelo se conservaron. Los enunciados y las referencias residen en los archivos de prueba. El [verificador](test/qwen_reasoning.py) contrasta el texto final con la respuesta del servidor local, comprueba las llamadas y los tokens y exige una salida completa. Los resultados de otro motor no suman aciertos. Las respuestas esperadas nunca se envían al generador.

El adaptador reconoce un conjunto acotado de preguntas de un solo turno. Se excluyen las órdenes con herramientas, las instrucciones personalizadas, el historial, las consultas con un proyecto activo y la voz. Los cálculos se limitan a expresiones pequeñas, importes enteros, repartos exactos e intervalos del mismo día. Los aciertos se refieren a estas preguntas. Otros enunciados pueden requerir otra interpretación o agotar los intentos de validación.

Para repetir las cuatro series con el modelo instalado y datos sintéticos, desde la raíz de la instalación se ejecuta lo siguiente.

```powershell
foreach ($serie in 'diagnostic','reserve','unseen','control') {
    .\.venv\Scripts\python.exe tools\verify_local.py --evaluate --require-qwen --qwen-reasoning $serie
    if ($LASTEXITCODE -ne 0) { throw "Falló la serie $serie" }
}
```

## Antecedentes de las dos series originales del 20 de diciembre de 2026

**Qwen mantuvo los diez aciertos con una llamada por consulta.** La mediana de las diez consultas pasó de 46,52 a 9,07 segundos. El consumo bajó un 91,2 % en tokens y el tiempo medido un 80,5 %. La comparación usa tres procesos nuevos por versión, con prioridad reducida y el mismo modelo local. Se incluye el arranque. La carga del equipo puede afectar al tiempo.

|Serie|Aciertos por ejecución|Llamadas|Tokens de entrada y salida|Duraciones por ejecución|Mediana|
|---|---:|---:|---:|---|---:|
|Original antes del cambio|10/10|17|4314 + 42|[46,52](reports/evaluation-20261220T010650Z-713932.json), [52,16](reports/evaluation-20261220T010740Z-414850.json), [45,08](reports/evaluation-20261220T061429Z-620454.json) s|46,52 s|
|Original actual|10/10|10|355 + 28|[8,44](reports/evaluation-20261220T063245Z-c30ef6.json), [9,07](reports/evaluation-20261220T063312Z-4f02fc.json), [9,11](reports/evaluation-20261220T063340Z-6a98c0.json) s|9,07 s|
|Adicional actual|12/12|12|626 + 34|[12,00](reports/evaluation-20261220T063257Z-da047d.json), [12,36](reports/evaluation-20261220T063325Z-201b00.json), [13,29](reports/evaluation-20261220T063353Z-06d481.json) s|12,36 s|

Las seis ejecuciones de esta etapa tienen la misma huella de archivos. Cada una pasó 46 controles de agentes. Se comprobaron la igualdad de los enunciados y referencias originales con la revisión `cb4b1f6`, el motor, el modo de entrada y los tokens de salida. Las diez pruebas originales incluyen una repetición en modo chat. Las doce adicionales tienen enunciados distintos. También pasaron 96 pruebas de Python con avisos como errores y 23 de Node. El ensayo de estabilidad de 24 horas se realizó con una copia anterior.

En una [comprobación independiente de la ruta de chat](reports/qwen-chat-ampliado-20261220.json) se forzó Qwen en una copia temporal de Liseth. Se contaron las solicitudes HTTP al modelo y se contrastaron sus tokens con los del chat. La serie original obtuvo 10/10 en 10 llamadas con 886 tokens y 15,82 s acumulados. La adicional obtuvo 12/12 en 12 llamadas con 1666 tokens y 30,99 s. Esta medición incluye el enrutador y el perfil automático cuando la consulta lo necesita.

### Qué cambió en los doce ejercicios adicionales

La serie `es-2026.12.20-1` tiene seis preguntas directas y seis de lectura de Python en formato de chat. Se fijaron los enunciados y las respuestas antes de la [primera medición](reports/evaluation-20261220T062609Z-8dc0f1.json). Hubo ocho aciertos y cuatro fallos. Se usaron los fallos para mejorar el adaptador. Desde ese momento, la serie sirve para detectar regresiones. Las puntuaciones describen preguntas conocidas y la instalación local.

|Tarea|Respuesta inicial|Respuesta tras el cambio|Cómo prepara Liseth la consulta|
|---|---|---|---|
|Distancia en tres horas a 12 km/h|45|36|Envía al modelo el producto de horas enteras y velocidad en km/h.|
|Cambio de reunión de lunes a jueves|Lunes|Jueves|Identifica las etiquetas de fecha anterior y nueva y conserva ambos días.|
|Longitud de una tupla con elementos repetidos|7|5|Reconoce también «devuelve solo el número» y conserva una unidad por posición.|
|Máximo de 11, 2 y 7|8|11|Pide comparar los valores literales y comprueba la respuesta.|

El [primer ajuste](reports/evaluation-20261220T062911Z-019b60.json) logró 12/12 con 13 llamadas. La consulta del mínimo requirió un segundo intento. Al presentar el mínimo como una expresión matemática, la serie pasó a doce llamadas. La serie original [mantuvo el 10/10](reports/evaluation-20261220T062926Z-b7d361.json). Para sumas, recuentos, mínimos, máximos y distancias que cumplen las condiciones, Liseth valida el número generado después de recibirlo. Si vuelve a fallar, devuelve un error al enrutador. El informe incluye las llamadas y los tokens procesados aunque la validación rechace la respuesta.

Las transformaciones se limitan a peticiones de formato preciso. La distancia exige horas y km/h enteros y positivos. Las fechas requieren una frase de cambio con ambos días de la semana explícitos y una petición del nuevo día. Estas pruebas usan datos sintéticos y no cambian calendarios. Una pregunta abierta, con historial, con instrucciones propias o de otro proyecto mantiene su contexto. El recuento de tokens mide texto procesado, sin estimar consumo eléctrico.

Para repetir ambas mediciones por separado desde la instalación se usan estos comandos.

```powershell
.\.venv\Scripts\python.exe tools\verify_local.py --evaluate --require-qwen --max-qwen-calls 10
.\.venv\Scripts\python.exe tools\verify_local.py --evaluate --require-qwen --qwen-transfer --max-qwen-calls 12
```

## Diez casos de Qwen · versión de modelos 2026.12.19-2

La [medición inicial](reports/evaluation-20261220T005914Z-1a2567.json) reprodujo los dos errores de la revisión anterior. Los cuatro casos directos pasaron. Con el perfil automático completo, el modelo falló en la longitud de una lista y en la suma de cuatro elementos. Se conservaron los enunciados, las referencias y la comparación normalizada. La prueba de control repite la pregunta original de Python mediante `contents` y el contexto completo del ensayo exploratorio. Son diez comprobaciones con nueve enunciados distintos.

|Entrada|Tarea|Respuesta comprobada|
|---|---|---|
|Directa|17 + 8|25|
|Directa|`sum([3,4,5])`|12|
|Directa|Ciudad de entrega|Lima|
|Directa|Distancia en 2 horas a 40 km/h|80|
|Chat|`sum([3,4,5])` con contexto|12|
|Chat|`sum([2,6,7])`|15|
|Chat|`len([4,5,6])`|3|
|Chat|`sum([1, 2, 3, 4])`|10|
|Chat|`max([2, 6, 7])`|7|
|Chat|`sum([3, 4, 5])` con espacios|12|

### Primera optimización del 20 de diciembre, previa a la ampliación

El modelo instalado Qwen2.5-0.5B-Instruct Q4_K_M mantuvo los diez aciertos. Cada medición empezó en un proceso nuevo con prioridad reducida y datos sintéticos. Las preguntas, las respuestas de referencia y el criterio de acierto se conservaron. Se sumó la duración de las diez consultas de cada ejecución, incluido el arranque del modelo. Las cifras de tiempo dependen de la carga del equipo.

|Indicador por batería|Anterior|Optimizada|Reducción|
|---|---:|---:|---:|
|Aciertos en cada ejecución|10/10|10/10|Sin cambio|
|Llamadas locales|17|10|41,2 %|
|Tokens de entrada|4314|473|89,0 %|
|Tokens de salida|42|28|33,3 %|
|Tokens totales|4356|501|88,5 %|
|Mediana del tiempo acumulado|46,52 s|10,14 s|78,2 %|

Las tres ejecuciones anteriores duraron [46,52 s](reports/evaluation-20261220T010650Z-713932.json), [52,16 s](reports/evaluation-20261220T010740Z-414850.json) y [45,08 s](reports/evaluation-20261220T061429Z-620454.json). La [primera prueba del cambio](reports/evaluation-20261220T061731Z-d17869.json) duró 16,51 s. Las tres repeticiones con la misma versión final del adaptador duraron [9,09 s](reports/evaluation-20261220T062323Z-fe2926.json), [10,14 s](reports/evaluation-20261220T062335Z-d345be.json) y [10,19 s](reports/evaluation-20261220T062349Z-b5fd10.json). En cada una pasaron los 46 controles de agentes. Los tokens representan texto procesado y generado. No se midió el consumo eléctrico.

La [prueba separada del chat](reports/qwen-chat-cost-20261220.json) observó directamente 10 peticiones al servidor de Qwen en 10 turnos de `/api/brain/chat`. Hubo 10 aciertos, 976 tokens de entrada, 28 de salida y 14,54 s acumulados. La pregunta sobre el acta conservó el contexto del chat. El informe incluye además dos sumas fuera de la batería. Qwen propuso 6 para `2+2+2+2` y 9 para `4+3+1+2`. El segundo procedimiento devolvió 8 y 10 respectivamente, con cuatro llamadas por ejercicio incluido el primer intento.

### Cómo funciona

Cuando se pide un único número para un `print` de Python, Liseth analiza la sintaxis sin ejecutar el código. En `sum` o `len` sobre listas o tuplas literales de dos a seis enteros no negativos de hasta seis cifras, conserva los operandos o representa cada elemento por una unidad. Para consultas numéricas independientes reduce el perfil automático. Las instrucciones específicas, los proyectos activos, el historial y la voz quedan fuera de la nueva vía rápida.

Con tres a seis términos, la vía rápida envía una sola expresión a Qwen. La comprobación aritmética local valida la respuesta generada. Si el resultado es incorrecto, viene vacío o se corta, Qwen suma por parejas con un máximo total de seis llamadas. Un filtro del modelo detiene el intento. Si el resultado final sigue siendo incorrecto se informa de un error. La respuesta procede del modelo y la comprobación nunca le entrega el total. La puntuación mide el conjunto de Liseth y Qwen en estos ejercicios.

Para repetir la verificación con un límite de llamadas en la instalación de escritorio se usa el siguiente comando.

```powershell
.\.venv\Scripts\python.exe tools\verify_local.py --evaluate --require-qwen --max-qwen-calls 10
```

El límite comprueba el total de la batería al terminar y permite detectar regresiones. Cada informe registra `models.qwenUsage` con llamadas, tokens y milisegundos. Con [un límite de nueve](reports/evaluation-20261220T062411Z-c5305a.json) el proceso devolvió código 1 aunque acertó las diez. También pasaron 90 pruebas de Python con avisos como errores y las 23 pruebas de Node. La prueba de estabilidad corresponde a una copia anterior.

### Historial de la versión de 17 llamadas

El adaptador de Qwen analiza la sintaxis de un `print` con `sum` o `len` cuando se pide un único número. Para listas y tuplas literales de dos a seis enteros no negativos de hasta seis cifras, conserva cada operando de la suma o representa cada elemento por una unidad al contar. Las demás expresiones siguen la ruta habitual. El adaptador pide sumas por parejas al modelo, valida cada subtotal y conserva el término sin pareja. El último paso mantiene el contexto recibido y la respuesta es la que genera Qwen. Ningún paso ejecuta el código del mensaje. La batería utiliza inferencia local asistida por este adaptador. No equivale a diez aciertos del modelo sin preparación de la entrada.

El primer [informe después del ajuste](reports/evaluation-20261220T010218Z-b86c2b.json) registra 10/10. Frente a la medición inicial, la batería pasó de 10 a 17 llamadas locales, de 3868 a 4314 tokens de entrada y de 27 a 42 de salida. La duración acumulada de las diez consultas pasó de 42,22 a 43,11 segundos en esas dos mediciones. Las duraciones dependen de la carga. El límite por expresión admitida es de cinco llamadas antes de un posible reintento de voz. Un subtotal truncado, vacío o no numérico detiene la operación. Un subtotal numérico incorrecto puede propagarse.

En la [prueba de la ruta de chat](reports/qwen-chat-10-20261219.json) se forzó `qwen-local` en una copia temporal. El primer intento acertó 8 de 10 y falló en aritmética directa y distancia. Se acotó el contexto automático en operaciones numéricas sencillas y problemas de tasa y duración que no remiten a datos personales. Se preservan las instrucciones de sistema expresas, el historial de varios turnos y el proyecto seleccionado. El segundo intento acertó las diez y `test_installed_language_model` volvió a comprobarlas por `/api/brain/chat` con tokens de salida. La ruta normal de Liseth sigue pudiendo resolver operaciones simples localmente con su calculadora.

### Repeticiones de la versión de 17 llamadas

La [primera comprobación final](reports/evaluation-20261220T010650Z-713932.json) y la [segunda comprobación final](reports/evaluation-20261220T010740Z-414850.json) usaron procesos nuevos y la misma huella de archivos. Cada una obtuvo diez aciertos de diez, 17 inferencias locales y cero errores en los 46 controles de agentes. La comprobación estricta exige para cada caso una respuesta única, modo de entrada correcto, motor Qwen, llamadas registradas y tokens de salida. El resultado se refiere a la instalación y las preguntas indicadas. Las duraciones acumuladas de las diez consultas fueron 46,52 y 52,16 segundos. En regresión pasaron los 76 casos seleccionados y las 23 pruebas de Node.

La evaluación de agentes mantiene su versión separada. Los resultados de esta muestra no garantizan precisión en otros ejercicios de programación.

## Antecedentes de la batería de cuatro casos · 19 de diciembre de 2026

La evaluación original marcó como fallido el caso de lectura de Python. El de distancia ya era correcto. Se reprodujo `6` para `print(sum([3,4,5]))` con temperatura normal y con temperatura cero. Al separar el código del enunciado, el resultado todavía variaba con las solicitudes anteriores. La versión nueva separa el fragmento del resto de la pregunta y solicita generación sin muestreo ni reutilización de la caché del prompt cuando se requiere una salida exacta. La conversación libre conserva el muestreo previo. Procesar el texto completo puede aumentar el tiempo de espera.

El [primer ensayo estricto](reports/evaluation-20261220T005042Z-8d4416.json) y las repeticiones [segunda](reports/evaluation-20261220T005235Z-d645d0.json) y [tercera](reports/evaluation-20261220T005243Z-0b22ac.json) dieron 4/4 en la llamada directa. El chat completo todavía respondió `18` con el perfil automático en una prueba separada. Para una pregunta numérica de Python autocontenida de un solo turno sin proyecto, herramientas explícitas ni instrucción de sistema personalizada, el chat evita añadir memorias y perfil al contexto de Qwen. Se analiza la sintaxis para comprobar si aparecen referencias externas. El código del usuario nunca se ejecuta ni se calcula la respuesta con el analizador. Qwen devolvió `12` por la ruta de chat, con 87 tokens de entrada frente a 593. El caso se repitió en `test_installed_language_model`.

### Cómo comprobarlo

```powershell
.\.venv\Scripts\python.exe tools\verify_local.py --evaluate --require-qwen
```

Se conservan los cuatro enunciados, las referencias y el criterio de comparación de la versión `2026.12.19-1`. La opción estricta exige una única respuesta correcta de Qwen con tokens de salida para cada caso. Una respuesta ausente, duplicada, incorrecta o atribuida a otro motor impide aprobar. El motor de reglas y la calculadora local se informan por separado. Cada informe conserva la huella de su copia, el motor, las duraciones y el consumo. La primera huella difiere por la ampliación de pruebas y las posteriores por la integración con el chat.

### Resultado de la versión integrada

Tres procesos independientes con la misma huella de código y pruebas dieron 4/4 en [la primera ejecución](reports/evaluation-20261220T005551Z-5d31f5.json), [la segunda](reports/evaluation-20261220T005600Z-1aa05d.json) y [la tercera](reports/evaluation-20261220T005609Z-3cfe32.json). Se verificó que `MODEL_CASES` coincide con la revisión base `68f0c0b`. En los tres informes también se aprobaron los 46 controles de agentes.

|Caso original|Respuesta comprobada|Aciertos|
|---|---|---|
|Instrucciones de formato|25|3 de 3|
|Lectura de Python|12|3 de 3|
|Extracción de un documento|Lima|3 de 3|
|Distancia recorrida|80|3 de 3|

El motor es Qwen2.5-0.5B-Instruct Q4_K_M. Se ajustó el adaptador de inferencia sin reentrenar el modelo. En el ensayo exploratorio inicial con contexto de sistema completo se acertaron cuatro de seis variantes. Los errores de longitud y suma de listas dieron origen a la batería ampliada y al ajuste descrito al principio de este documento.

## Mediciones iniciales

La versión `2026.12.19-1` de `app/services/evaluation.py` ejecuta comprobaciones independientes del texto de los agentes. En PowerShell, desde la instalación, se ejecuta `.\.venv\Scripts\python.exe tools\verify_local.py --evaluate`. Genera un archivo único en `reports` con huella de la copia, identificadores, duración, resultados por caso y coste externo nulo. Se usan datos sintéticos. Las excepciones se identifican por tipo. Las ejecuciones se pueden comparar por versión y caso.

Los ocho perfiles Hermes tienen una prueba de selección y una operación comprobable de su dominio. Por ejemplo, el analizador distingue código incompleto y válido, se comprueban campos de una cita sintética y se verifica la conversión de WAV a PCM. Los diez agentes autónomos comprueban delegación válida, rechazo de ciclos y rechazo de una herramienta fuera de contrato. Son pruebas de componentes y permisos. No acreditan una investigación completa, una modificación de producción ni todas las habilidades de un agente.

La puntuación es la proporción de casos cumplidos multiplicada por cien. No se importa una puntuación del agente. El primer ensayo reveló una asignación incorrecta para FODA. Tras corregirla se superaron 46 controles de 46. El ensayo de motores compara respuestas normalizadas con referencias de instrucciones, lectura de código, extracción y razonamiento. Se informa por separado para no ocultar fallos del modelo tras una buena puntuación de permisos.

[Medición inicial](reports/evaluation-20261219T195413Z-6aab91.json) y [repetición](reports/evaluation-20261219T195558Z-84757a.json). Los cuatro casos no son suficientes para inferir superioridad general. En particular, la lectura de código falló en las dos mediciones de Qwen. El motor de reglas se informa como referencia, sin atribuirle inferencia neuronal ni uso de tokens de proveedor.
