# Uso sin conexión

Empezar sin conexión aplica el perfil offline, usa CPU y el motor básico, sin autorización de herramientas, voz, proveedores remotos ni presupuesto de red. El historial local está activado de forma inicial. Para cambiar permisos detén el servicio y revisa Preferencias y Permisos.

El motor básico sirve para consultas sencillas y respuestas de reserva. Qwen local necesita un servidor llama-server.exe de confianza y model.gguf compatibles en data/local-chat. El panel comprueba que el servidor pueda iniciar. La voz local requiere una voz instalada de Windows y el modelo Vosk español en data/models/vosk-model-small-es-0.42. Los modelos se obtienen por separado. No se descargan en segundo plano.

El perfil restringe sockets y DNS externos desde Python y aplica una política de contenido al navegador. El servicio escucha en 127.0.0.1. El control no cubre procesos independientes, extensiones del navegador ni toda biblioteca nativa. Evita habilitar herramientas externas si necesitas aislamiento estricto. Usa la protección de red del sistema en entornos que la exijan.

Las búsquedas en Internet, Google STT, proveedores remotos, mensajería, pasarelas y consulta HTTPS de actualizaciones requieren conexión y configuración. La comprobación de archivos locales firmados sigue disponible.
