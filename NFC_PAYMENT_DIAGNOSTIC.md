# Diagnóstico NFC y pagos de LISETH

18 de diciembre de 2026 · Windows 11 de 64 bits · base 4.1.0 · revisión local de Codex

**Resultado**. Existe un lector de proximidad utilizable desde el escritorio. La apertura, la espera y el cierre se comprobaron en este equipo. Quedan abiertas las pruebas con una etiqueta física y con un terminal del proveedor. El equipo no realizó cargos ni reembolsos.

## Qué fallaba

La interfaz deducía la presencia de hardware por el navegador. En caso de error creaba identificadores aleatorios, mostraba un recibo por temporizador y enviaba una lectura sintética al historial. El servicio aceptaba el contenido de una etiqueta como pago completado. El código de credenciales concedía acceso por un UID preinstalado. El botón de la bóveda intentaba escribir el secreto como texto. El generador de facturas inventaba un CUFE incluso al fallar el servidor. Los planes, las recargas y los reembolsos podían cambiar los saldos de la plataforma sin confirmación externa. Los registros antiguos se conservan y **no deben usarse para conciliar cobros sin cotejarlos con el proveedor**.

## Qué se puede usar

| Tipo | Operación | Resultado comprobable |
|---|---|---|
| A | Lectura de etiquetas | Windows Proximity y Web NFC. Dos suscripciones reales de un segundo terminaron en HTTP 408 sin etiqueta. Se decodificaron texto, URL y una vCard en memoria. |
| B | Escritura | vCard mediante NDEF. Requiere confirmar la sustitución del contenido. Se espera el evento del dispositivo. Pendiente escribir y releer una etiqueta de prueba. |
| C | Intercambio | Enlaces de sesión y entrega de una URL HTTPS con consentimiento, caducidad y un canje. El enlace apunta al servidor local. Sin transferencia directa de bytes entre teléfonos. |
| D | Identificación | UID reconocido como etiqueta de sesión, sin privilegios. Desafío con caducidad y uso único para la prueba del protocolo. Ningún inicio de sesión ni autorización de pagos depende de él. |
| E | HCE | No implementado. El programa no emula tarjetas. |
| F | Cobro desde el Broadcom | Bloqueado. No se ha acreditado como terminal de pagos ni existe un SDK de aceptación configurado para este lector. |
| G | Terminal externo | Adaptador de pruebas Stripe Terminal mediante servidor. Configuración ausente. El entorno oficial no se ha ejercitado. |
| H | Tokenización de cuentas | Sin asociación a tarjetas de usuarios. Una referencia a un PaymentIntent identifica una operación del terminal. |

## Evidencia del equipo

Windows 11 Enterprise Insider Preview 10.0.26340, Python 3.14.5. Entre 222 dispositivos presentes aparecieron dos lectores USBCCID de Microsoft (WUDF), el controlador NFC USB y NFC Proximity Provider con estado OK. SCardSvr estaba en ejecución y ScDeviceEnum detenido. Se mantuvo su configuración. PC/SC devolvió Broadcom Corp Contacted SmartCard 0 y Broadcom Corp Contactless SmartCard 0, ambos disponibles y sin tarjeta en la consulta. Se usaron [SCardListReadersW](https://learn.microsoft.com/en-us/windows/win32/api/winscard/nf-winscard-scardlistreadersw) y [SCardGetStatusChangeW](https://learn.microsoft.com/en-us/windows/win32/api/winscard/nf-winscard-scardgetstatuschangew). No se enviaron comandos al chip.

En la sesión restringida PC/SC devolvió 0x5 y WinRT informó que faltaba identidad de paquete. Fuera del aislamiento, [GetDefault](https://learn.microsoft.com/en-us/uwp/api/windows.networking.proximity.proximitydevice.getdefault) expuso 10 240 bytes y 163 840 bits/s nominales. Son límites del sensor. La capacidad de una etiqueta depende de su tipo y estado. Se instalaron en el entorno virtual winrt-Windows.Networking.Proximity y ndeflib 0.3.3. La consulta reproducible es `GET /api/nfc/hardware` con acceso de propietario.

En Windows, abrir NFC y seleccionar «Leer». La operación espera hasta 15 segundos y libera la suscripción al salir, cancelar, perder al cliente o agotar el tiempo. Solo se presentan registros inertes. Para escribir se usa [NDEF:WriteTag](https://learn.microsoft.com/en-us/windows-hardware/drivers/nfc/tag-writing). La transmisión confirmada debe cotejarse con una nueva lectura. En un cliente con [Web NFC](https://developer.chrome.com/docs/capabilities/nfc) se requiere un contexto seguro, página principal, interacción del usuario y permiso. No se abrió el servidor hacia otras redes.

## Pago de prueba

Se eligió una integración de servidor aislada del resto de la facturación. La [lista regional de Stripe](https://docs.stripe.com/terminal/payments/regional) consultada no incluye Colombia. El adaptador se limita a una cuenta, ubicación y lector de pruebas de EE. UU. en USD. [Stripe documenta sus métodos y condiciones por país](https://docs.stripe.com/terminal/payments/regional?integration-country=US). No cambiar la ubicación declarada para eludir la disponibilidad regional. Para COP queda pendiente una adquirencia habilitada en la región y un dispositivo admitido por el proveedor.

Variables opcionales de entorno en el proceso Python, sin valores en Git.

| Variable | Uso |
|---|---|
| LISETH_TERMINAL_COUNTRY | US únicamente para la configuración admisible. |
| LISETH_TERMINAL_READER | Identificador del lector registrado en la cuenta de prueba. |
| LISETH_TERMINAL_TEST_KEY | Clave de pruebas del servidor. Se rechaza el prefijo de producción. |
| LISETH_TERMINAL_WEBHOOK_SECRET | Firma del endpoint exclusivo de pruebas. No reutilizar el secreto SaaS. |

1. El usuario envía una referencia UUID, importe decimal, USD y método stripe_terminal a `POST /api/nfc/create-payment`. El servidor limita los campos y convierte a centavos, entre 50 y 99 999 999.
2. SQLite reserva la referencia en `data/terminal_test.sqlite`. La reutilización con importe o lector distinto se rechaza. La [idempotencia de Stripe](https://docs.stripe.com/api/idempotent_requests) se aplica por fase. Ante creación incierta, el navegador conserva la referencia. Tras 23 horas se impide reenviar una creación ambigua.
3. El servidor crea el PaymentIntent de prueba con card_present y solicita [procesamiento al lector](https://docs.stripe.com/api/terminal/readers/process_payment_intent). Nunca se envían PAN, PIN, códigos de seguridad ni contenido de etiquetas. El SDK usa TLS, tiempos de espera y cero reintentos automáticos.
4. «Consultar» reconcilia mediante la API del proveedor. Se exigen entorno, ID, metadatos, moneda, importe, importe recibido y cargo capturado coincidentes. «Cancelar» comprueba qué operación tiene el lector antes de [detener su acción](https://docs.stripe.com/api/terminal/readers/cancel_action) y cancelar el intento.
5. El endpoint `POST /api/nfc/payments/webhook` rechaza eventos grandes, firmas inválidas y eventos de producción. Registra identificadores únicos y vuelve a consultar al proveedor. Se mantienen las restricciones locales. No se habilitó un túnel ni se expuso el equipo. Véase [verificación de webhooks](https://docs.stripe.com/webhooks).
6. El registro de eventos del terminal es independiente del historial volátil de etiquetas. Las lecturas y la limpieza de ese historial no modifican pagos. Un fallo de red produce una solicitud de conciliación, nunca un recibo nuevo.

| Estado | Significado |
|---|---|
| CREATED, PENDING | Reserva local o intento pendiente de método. |
| PROCESSING, REQUIRES_ACTION | En trámite, intervención o revisión necesaria. Incluye reembolso parcial. |
| AUTHORIZED, CAPTURED | Autorización pendiente de captura o captura comprobada. |
| FAILED, CANCELLED, EXPIRED | Rechazo comunicado, cancelación o vencimiento comunicado. Un timeout local no equivale a una cancelación. |
| REFUNDED | Devolución total observada al consultar el cargo. No se inicia un reembolso desde el panel. [Referencia del proveedor](https://docs.stripe.com/refunds). |

**Separación comercial**. La recepción de pagos SaaS exige la firma propia, la cuenta, el plan, el ciclo y el importe esperado. Los eventos de prueba no habilitan beneficios comerciales. La validación de Checkout requiere los metadatos de servidor liseth_user, liseth_plan y liseth_cycle. La creación de sesiones comerciales y las recargas o devoluciones iniciadas localmente siguen bloqueadas sin un flujo autorizado de liquidación. Véase [confirmación de Checkout](https://docs.stripe.com/checkout/fulfillment).

## Validación pendiente

Se comprobaron de forma local estados, integridad de SQLite, datos inconsistentes, duplicados, falta de credenciales, tiempo límite, cancelación de cliente y firma inválida. Estas pruebas no demuestran aceptación bancaria. Faltan una etiqueta de práctica prescindible y una sesión de [pruebas oficiales de Terminal](https://docs.stripe.com/terminal/references/testing) con éxito, rechazo, cancelación, pérdida de conexión, entrega repetida, recuperación y devolución. No hay homologación PCI o EMV atribuible a este proyecto. No habilitar uso comercial basándose en estas pruebas.
