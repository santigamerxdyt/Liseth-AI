# SaaS · cuentas, permisos y consumo

Se conserva el esquema de cuentas, los seis niveles, la configuración de pagos y los precios existentes. El modo gratuito local sigue separado. El chat de escritorio y los datos globales del motor quedan reservados al propietario o creador. Las cuentas utilizan `POST /api/saas/conversations/{id}/messages` con su propio token. Esta separación cambia el acceso de clientes que enviaban sus consultas directamente a `/api/brain/chat`.

## Liquidación de un turno

En el panel FastAPI, al iniciar sesión con una cuenta SaaS, el envío principal usa la conversación seleccionada en el espacio de cuenta. Si no se ha seleccionado una, crea una al enviar el primer mensaje. El modo de cuenta admite texto. Su botón de consulta externa se desmarca después de una petición. El navegador envía únicamente el contenido nuevo y la indicación de consulta externa. No incluye la identidad del escritorio, historial de otras conversaciones, herramientas ni adjuntos. Se recuperan hasta 200 mensajes por apertura desde el panel. El servicio usa el turno actual y los recuerdos permitidos sin reconstruir toda la conversación como contexto de inferencia.

1. Validar titular, suscripción, modelo, nivel y cuotas. Rechazar modelos o skills desconocidos y skills sin ejecutor comercial.
2. En modo local predeterminado se usan reglas acotadas para aritmética, flujo de caja, registro de recuerdos o explicación de límites. Se identifica `liseth-rules-v1`. El libro conserva la operación con cero créditos y tokens. Cuenta un mensaje diario.
3. Con `use_live_ai=true` el usuario solicita una consulta al proveedor del modelo seleccionado. Se exige clave de esa cuenta. No se usa la clave del anfitrión, ni herramientas del ordenador, ni cambio automático de proveedor. La consulta puede originar un coste externo en la cuenta del usuario. Se envía la petición y, con memoria habilitada, hasta dos recuerdos filtrados. El adaptador usa el identificador solicitado y el consumo devuelto por el proveedor.
4. Verificar texto y tokens positivos, volver a comprobar la cuota y comprobar que los contadores coinciden antes de modificar saldo, mensajes y libro en una transacción. Los adaptadores dependen de que los identificadores del catálogo correspondan a modelos disponibles. El importe en USD sigue siendo una estimación del catálogo. Se eliminó la reducción ficticia del 28 % y la caché que ignoraba el historial.

Los fallos de proveedor devuelven 503 sin débito interno. Una llamada ya recibida por un tercero podría facturarse allí aunque falle la verificación o el saldo cambie. La consulta de consumo y el libro siguen en `/api/saas/usage` y `/api/saas/credits/ledger`. La conversación conserva el modelo configurado y cada mensaje acredita el ejecutor real.

## Evidencia y alcance

`test_meter_only_verified_calls` comprueba aislamiento del panel, claves propias, dos éxitos y cuatro fallos controlados con un proveedor sustituido. Las pruebas de planes y libro se hicieron con cuentas desechables. No se procesaron cobros reales. Antes de abrir a terceros se necesita conciliación con proveedores, reserva de presupuesto externo, idempotencia por solicitud, revisión de carreras entre procesos y validación de pasarelas de pago.
