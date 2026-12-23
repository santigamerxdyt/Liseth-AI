# Coordinación de LISETH

## Pruebas de estabilidad del 20 y 22 de diciembre de 2026

El primer ensayo del paquete 6133f70 terminó con tres pausas y cierre verificado. Se conservó su informe. Codex reservó scratch/l5-estabilidad-20261222 para repetir la prueba desde otra instalación del mismo ZIP. El segundo registro se actualiza en reports/estabilidad-86400s-liseth5-20261222.json. El proceso completa y cierra su propia instancia. Mantener la prueba, el paquete y el informe en curso fuera de las ediciones de otras ramas.

Las correcciones posteriores se revisan en codex/integracion-nfc-auditoria y se prueban sobre otra instalación desechable. La aceptación prolongada solo se atribuirá a la huella del artefacto observado. La solicitud de ensayo en otro equipo sigue pendiente. Véase [seguimiento de estabilidad](reports/LISETH5_ESTABILIDAD.md).

## 20 de diciembre de 2026 · Candidata 5.0.0 para Windows

Codex mantiene la integración en codex/integracion-nfc-auditoria sobre 2085104. El trabajo se repartió en árboles separados. El equipo de integración revisó y copió los módulos y sus pruebas antes de enlazarlos con FastAPI, el panel local y el instalador. La rama principal conserva los cambios externos y las credenciales locales.

| Rama | Responsabilidad | Contrato de integración |
| --- | --- | --- |
| codex/l5-datos | Bloqueo, SQLite y respaldos | Una instancia, copia previa y restauración sin sobrescritura. |
| codex/l5-versiones | Inventario y actualizaciones | Firma Ed25519, aprobación local, pruebas antes y después de la activación. |
| codex/l5-operaciones | Incidencias, recuperación y mantenimiento | Solo eventos controlados y acciones autorizadas. |
| codex/integracion-nfc-auditoria | Integración, perfiles, instalador, documentación y validación | Revisión de cada cambio, instalación sin red y comprobación con datos ficticios. |

### Solicitud documentada para Antigraviti

Sin canal directo ni confirmación de recepción. Reservar un árbol propio para un ensayo independiente en otro Windows 11 x64. Contrastar la huella del ZIP, probar un perfil de Windows nuevo sin paquetes globales, realizar instalación, recuperación y retirada. Devolver únicamente resultados, tiempos, versiones y códigos de error sin rutas privadas. No modificar app/ops, instalador, interfaz ni inventario compartidos durante la revisión. Preparar propuestas en una rama separada. Codex revisará diferencias y repetirá aceptación antes de una integración posterior.

Codex trabaja en `codex/integracion-nfc-auditoria`, copia independiente de `64058c1` en `scratch/codex-integracion`. Estado inicial del 18 de diciembre de 2026. En main había cambios de Obsidian y mediciones en curso. Se conservan intactos. Las ramas feature/jarvis-hardening, feature/jarvis-upgrade y feature/python-migration quedan fuera del alcance de la integración.

## Seguimiento del 19 de diciembre

La revisión `63883b0` reproduce el `ValueError` de Qwen con la transcripción del cuento y un modelo ya cargado. La corrección limita las repeticiones en voz y regenera una sola vez las respuestas vacías o truncadas. El [informe de diagnóstico](reports/qwen-voz-diagnostico-20261219.json) identifica las versiones comparadas, las semillas, los resultados y las huellas de los archivos. Las tres conversaciones sintéticas posteriores completaron todos los turnos. A las 14:41:58 UTC−5 la copia de `cccbecb` mantenía 322 muestras y 1288 consultas sin fallos, bloqueos ni huecos. La corrección de Qwen se verificó por separado.

La revisión `888fc98` añade permiso de Google por conversación, conserva la pausa tras «Liseth» y prepara el canal de eventos del panel antes de la primera pregunta. Dos pruebas consecutivas con audio sintético sin Vosk completaron tres turnos cada una y cuatro interrupciones en total. Los [resultados y diagnósticos](LISETH_TECHNICAL_IMPROVEMENTS.md#conversación-con-google-sin-vosk) se guardaron por separado. Pasaron 657 casos de Python y 23 de Node. Se repitieron 172 casos relacionados con el panel y el motor tras el último ajuste. A las 14:27:58 UTC−5, la medición de `cccbecb` llevaba 308 muestras y 1232 solicitudes sin fallos ni huecos. Conservó su huella y no incluye estos cambios.

La revisión `e62ed26` parte de `64884e5`. Se corrigió la carga de AIFF y se comprobó la transcripción real de Google en un entorno temporal sin Vosk. Se compararon los archivos instalados en el entorno exclusivo de Liseth con los de la prueba. El Python compartido conserva SpeechRecognition 3.16.1. La revisión pasó 652 pruebas estrictas de Python y 23 de Node. La instancia de 24 horas de `cccbecb` mantuvo su copia original y su proceso. El [registro de Google](reports/google-stt-sin-vosk-20261219.json) está separado del ensayo de resistencia.

La revisión `94703c4` actualizó requisitos, audio local, acceso a SQLite y pruebas, partiendo de `ed5f678`. Las 650 pruebas de Python pasaron en modo estricto y las 23 de Node se repitieron en la instalación principal. El proceso de resistencia de la copia `cccbecb` sigue independiente. La [comprobación breve](reports/estabilidad-12s-compat-20261219.json) usa otra carpeta e informe. Se revisaron las rutas antes de copiar los cambios y no se sustituyeron paquetes compartidos.

La revisión posterior `b308656` resolvió 255 avisos de Pyflakes en 105 archivos de app, añadió cuatro pruebas y actualizó dos herramientas de verificación. Se cotejaron las rutas con la base `317062b` antes de integrarlas en la carpeta principal. La regresión incluye 645 casos Python y 23 de Node. La instancia temporal de 24 horas sigue ejecutando el código de `cccbecb`. Se preservaron sin cambios el proceso y su copia temporal. El acceso al informe fue de solo lectura.

Codex guardó la primera revisión de estabilidad en `48e69c9` y el seguimiento en `cccbecb`. Las rutas compartidas se cotejaron con su versión previa antes de integrarlas en la carpeta principal. Se verificó la equivalencia de 310 archivos de la medición después de normalizar saltos de línea. La entrega incluye la cola, el núcleo autónomo, los avisos del panel y la validación de carpetas. Pasaron 641 casos de Python y 23 de Node.

La nueva instancia usa una copia temporal independiente del proyecto. Su [informe en vivo](reports/estabilidad-86400s-revision-20261219.json) y los dos informes anteriores permanecen fuera de los commits activos. No se cambió de rama en la instalación principal ni se reiniciaron sus aplicaciones. Las versiones en ejecución anteriores al cambio conservan el código que ya tenían cargado.

## Registro del 18 de diciembre

| Responsable | Alcance y rutas | Estado y dependencias |
|---|---|---|
| Codex | app/services/nfc_service.py, app/services/terminal_payments.py, app/routers/nfc_router.py, app/actions/nfc_action.py, app/services/saas_service.py, app/core/models.py | En revisión. Riesgo de confirmaciones locales sin proveedor. Requiere PC/SC y una cuenta de pruebas para el tramo externo. |
| Codex | index.html y copias generadas, pruebas, herramientas de validación e informes | Revisar diferencias con la base antes de integrar. |
| Antigraviti u otro colaborador | Cambios ya presentes en app/autonomous, app/main.py, analizador y documentación del núcleo 4.1 | Autoría individual y trabajo activo sin confirmar. Conservar las modificaciones y validar la integración. |

No hay canal directo de comunicación verificado. Este registro permite coordinar las rutas compartidas. El informe de estabilidad pertenece a otra instancia. Evitar editarlo o interrumpirla. Las pruebas usan directorios temporales, datos sintéticos y audio silenciado.

## Cierre y solicitud de integración

Codex revisó las áreas compartidas antes de la entrega. El cambio del planificador se limita a la reserva de trabajo y la cancelación. En agentes y núcleo se valida el resultado observado. La interfaz se genera a partir de index.html. La carga de datos de instalación, los cambios de Obsidian, las credenciales y la ejecución de 24 h quedan fuera de esta entrega.

| Área | Resultado de Codex | Evidencia y dependencia pendiente |
|---|---|---|
| app/services/nfc_hardware.py, nfc_service.py, terminal_payments.py, app/routers/nfc_router.py | Diagnóstico, lectura y escritura de vCard, operación de prueba independiente y conciliación | WinRT abrió dos veces. Faltan etiqueta y proveedor de pruebas. |
| app/services/saas_service.py, invoice_service.py, app/routers/saas_router.py y modelos | Resguardo de saldos, rechazo de pagos sin respaldo y borrador local | Pruebas negativas y contabilidad aislada. Sin efectos financieros autorizados. |
| app/autonomous/agents.py, core.py, scheduler.py | Cierre completo de cola, reserva única y evidencia | 502 tareas canceladas, tres trabajadores y recuperación verificados. |
| app/services/capabilities.py, action_dispatcher.py, audit_manager.py, app/main.py y acciones de archivo y bóveda | Inventario en ejecución, eliminación de falsos éxitos y bloqueo de transmisión de contraseñas | Registro limitado a la sesión. Pendiente comprobar efectos externos por herramienta. |
| index.html, jarvis.html, app/static/index.html, tools, test y reports | Copias sincronizadas, pruebas ampliadas y controles automáticos | 624 de Python y 23 de Node. Véase TEST_REPORT.md. |

No se ha recibido confirmación directa de Antigraviti. Se solicita que revise la integración de las rutas compartidas y del núcleo antes de modificar esos archivos. El historial original de main se conserva. La revisión de colisiones se hace contra 64058c1 y los archivos locales actuales. Pendientes de integración externa quedan las validaciones físicas y de proveedor, sin publicación ni envío a un remoto.
