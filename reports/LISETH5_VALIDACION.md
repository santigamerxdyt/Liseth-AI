# Liseth 5.0.0 beta · Validación local del 20 de diciembre de 2026

**Resultado**. Apta para un piloto local aislado en el entorno comprobado. La publicación estable sigue pendiente. El ZIP preparado para este equipo contiene el instalador por usuario, la aplicación y 125 ruedas de dependencias.

| Artefacto | Identificación |
| --- | --- |
| Distribución | Liseth-5.0.0-beta-Windows-x64.zip |
| Tamaño | 152 849 214 bytes |
| SHA-256 | `439395b7e4af0f1587226e8cc49ee9a11136b4539ae25850a62b8a0a11a2cf2a` |
| Entorno | Windows 11 x64, CPython 3.14.5 |
| Evidencia de instalación | [Resultados del ensayo automatizado](liseth5-acceptance-20261220.json) |

## Qué se comprobó

- **Regresión**. Pasaron 843 casos en la copia aislada y 4 casos aparte con permisos de Windows. Los cuatro cubren enlaces, repositorios Git temporales y dos recorridos del panel de voz con audio simulado. Se trataron las advertencias de pytest como errores. Después se repitieron 45 casos de datos, perfiles y actualización, incluida la comprobación de la huella aprobada. Esta repetición no se suma al total de 847.
- **Calidad**. Pasaron 23 pruebas de Node, compilación de 333 archivos Python, Pyflakes, comprobación de dependencias y sincronía de HTML. Se comprobó también la sintaxis del JavaScript neutralizado.
- **Privacidad e integridad**. Se contrastaron los 279 archivos con el inventario y el contenido recién preparado. Se buscaron patrones de datos personales conocidos y de credenciales en los archivos de texto. No se incluyeron .env, bases, tokens, perfiles ni respaldos del equipo. Es una revisión acotada, sin certificación de terceros.
- **Instalación**. Se comprobó el flujo desatendido con entorno virtual nuevo, dependencias locales sin índice, inicialización, exclusión de arranque sin configurar, perfil offline, migración, consultas SQLite y prueba real del servicio. La instalación fue temporal. No se instaló Liseth en el perfil de uso diario.
- **Interfaz**. Se comprobaron seis pestañas y siete perfiles en un panel Tk oculto de ensayo. Edge abrió el HTML del ZIP final en un servidor aislado con audio silenciado y solicitudes externas bloqueadas. Mostró el perfil y deshabilitó micrófono y NFC. El envío desde la caja de texto recibió HTTP 200 sin errores de JavaScript. No se recorrieron manualmente todos los diálogos de Windows.
- **Continuidad**. Se reinició el servidor de prueba, se rechazó la operación concurrente y se comprobó el historial. Se recuperó una base desde una copia completa y se usó una incremental para instalar una segunda instancia. La aplicación leyó la conversación recuperada mediante la API. SQLite conservó el contenido de la memoria y la tarea pendiente modificada.
- **Actualización**. Se rechazaron una fuente sin confianza y un paquete alterado. Una clave Ed25519 efímera permitió probar el salto a una versión sintética 5.0.1 y volver a 5.0.0. Se comprobó la conservación de los registros y la desactivación sin eliminar datos. No se publicó esa versión ni se incorporó su clave al instalador.
- **Resistencia**. Las pruebas cubren corte durante cambios de esquema y activación, pérdida de almacenamiento, corrupción de copias, fallo de proveedor simulado, límites de reintentos, falta de espacio simulada, dependencias y perfiles inválidos. Las interrupciones se provocaron en procesos o mediante fallos controlados. No se apagó Windows.

## Hallazgos corregidos

La instalación aislada necesitaba greenlet para el módulo asíncrono de SQLAlchemy. La consulta inicial de memoria física no devolvía datos en este equipo. Se cambió a la memoria disponible para Windows. La detección de arquitectura dependía de una variable ausente en un proceso aislado. Se usa la plataforma del intérprete. Se ajustaron las variantes regionales aceptadas por el diagnóstico y la prueba que aún esperaba la versión 2.0.0.

## Interpretar el diagnóstico

De los 16 componentes, 7 pasaron la comprobación, 4 quedaron sin verificar, 3 figuraron sin configurar y 2 mostraron advertencias. No hubo estados de error. Se exportó el diagnóstico con el servidor detenido antes de instalar la clave de prueba. El estado del servicio se comprobó por separado mediante HTTP y apagado ordenado. Las advertencias corresponden a NFC y a la ausencia de una clave de distribución confiable. La voz, los pagos y la automatización estaban desactivados o sin configurar.

## Límites de aceptación

El ZIP carece de certificado de editor y de una clave pública de distribución configurada. La comparación de huellas acredita coincidencia con la copia evaluada. El operador debe verificar la procedencia. No se ha ensayado este ZIP en otro ordenador ni durante 24 horas. Tampoco se validaron pagos, NFC físico, cuentas SaaS, modelos externos, micrófono ni audio físico en esta compilación. La protección DPAPI requiere conservar el contexto de Windows. La operación local presupone una cuenta privada. El mantenimiento en segundo plano depende del servicio activo. La coordinación con Antigraviti queda documentada y no se ha recibido un ensayo independiente.

Para comenzar consulta la [guía de instalación](../INSTALLATION_GUIDE.md), la [guía de recuperación](../BACKUP_AND_RECOVERY.md) y la [evaluación de preparación](../LISETH_PRODUCTION_READINESS.md).
