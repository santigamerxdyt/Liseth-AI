# Liseth 5.0.0 · Evaluación de preparación

20 de diciembre de 2026 · Candidata beta local para Windows 11 x64

## Punto de partida

El proyecto combina FastAPI, SQLAlchemy asíncrono sobre SQLite, una interfaz HTML con recursos estáticos, lanzadores Python y una vía Node independiente. En desarrollo se inicia con run.py y existe una ventana de escritorio opcional. Los scripts y el entorno ya instalado permitían usar paquetes globales. En una instalación limpia faltó greenlet para SQLAlchemy. El inventario fijado incorpora esa dependencia y la variante local de SpeechRecognition.

Los archivos de configuración, credenciales, modelos, historiales, accesos directos personales y código compartían el árbol de trabajo. Las plantillas incluían identidad, contactos y destinos de pago específicos. Una copia directa del repositorio arrastraría esos valores. El empaquetado usa un inventario cerrado, neutraliza plantillas y comprueba las huellas. El desarrollo conserva sus archivos originales.

| Entorno | Datos, arranque y alcance |
| --- | --- |
| Desarrollo | Fuentes, .env y herramientas existentes. No distribuir la carpeta. |
| Pruebas | Datos ficticios, claves efímeras y copias desechables. Ninguna cuenta o pago real. |
| Usuario local | Carpeta privada, entorno virtual sin paquetes globales, perfil explícito, API de bucle local, un proceso por instalación. |
| Producción pública | Pendiente de firma del instalador, suministro de confianza, pruebas fuera del equipo, revisión de licencias y aislamiento entre usuarios. |

## Riesgos y prioridades

1. **Antes de distribuir**. Validar en otro Windows, certificar la procedencia del instalador por un canal independiente y comprobar dependencias, licencias y firmas. La confianza para actualizaciones parte vacía. La ejecución local presupone una cuenta de Windows privada. El acceso de otros procesos locales y la exposición de archivos en carpetas compartidas requieren revisión.
2. **Continuidad**. Los cambios controlados incluyen exclusión mutua, comprobación de integridad, corte de versiones interrumpidas y recuperación de datos en otro directorio. Hay que ensayar fallo físico, reinicio real de Windows, restauración en otro equipo con gestión de claves y estabilidad de 24 h de esta compilación. El ensayo anterior corresponde a otra revisión.
3. **Cobertura**. Revisar modelos opcionales, audio físico, NFC, pagos, SaaS, proveedores y automatización en entornos autorizados. La beta se limita a uso personal. La interfaz heredada puede mostrar integraciones sin configurar. El panel local y los resultados del diagnóstico son la referencia.
4. **Operación**. No se instalan servicios al arrancar Windows. Tras un reinicio se abre LISETH.bat. El cierre ordenado se solicita desde el panel. Copias, mantenimiento y supervisión requieren un proceso activo. La retirada preserva datos y archivos ajenos al inventario.

Ver INSTALLATION_GUIDE.md, OPERATIONS_MANUAL.md y RELEASE_PROCESS.md para controles, comandos y criterios de promoción.
