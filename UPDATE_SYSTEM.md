# Liseth Update Manager

El canal inicial de esta candidata es beta. En Preferencias se puede seleccionar stable, beta o development. La selección no instala nada. Cada activación y reversión requiere una confirmación. Solo se aceptan versiones superiores para el canal elegido. Un cambio del inventario de dependencias exige otro instalador.

## Confianza y aplicación

El responsable de distribución proporciona por un medio verificado una clave pública Ed25519 de 32 bytes en Base64. La instalación no incluye claves de prueba ni un editor habilitado. El archivo local .liseth-updates/trust.json acepta public_key y, opcionalmente, base_url HTTPS fija terminada en barra. Protege esa carpeta con la cuenta de Windows. No aceptes claves de un paquete recibido por una vía desconocida.

Detén Liseth. En Versiones consulta el estado y elige el manifiesto firmado del canal. El ZIP de código liseth-VERSION-CANAL.zip debe estar junto al manifiesto local. La herramienta comprueba firma, vigencia, plataforma, versión, tamaño, SHA-256, rutas e inventario. La consulta de red por CLI exige un perfil con conexión y la fuente autorizada. Se rechazan redirecciones. La firma se verifica con [Ed25519 de cryptography](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/).

Revisa el resultado antes de confirmar. Se comprueba la aplicación en un directorio temporal, se verifica el espacio, se crea un respaldo y se guarda el código anterior. Se reemplazan archivos comprobados y se prueba otra vez la aplicación en aislamiento. Vuelve a abrir el panel y comprueba inicio, datos y versión.

## Fallo o interrupción

Conserva .liseth-updates y las copias. La recuperación usa el registro pending y la instantánea verificada para reparar un cambio interrumpido. En Versiones elige Recuperar operación o ejecuta recover-update. Si ya se completó, usa Volver a la versión anterior. Se conserva una reversión de código. No se revierten automáticamente datos ni esquemas. Si cambiaron archivos locales, detente y revisa el conflicto. Recupera los datos aparte cuando corresponda.
