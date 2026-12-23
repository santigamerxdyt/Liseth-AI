# Instalar Liseth 5 en Windows

## Antes de abrir el paquete

Usa Windows 11 x64, Python 3.14 de 64 bits con el lanzador py, Tcl/Tk, venv y pip. Se requieren 2 GiB de memoria física y 2 GiB libres como mínimo para la instalación básica. Los modelos locales requieren recursos adicionales. Usa una carpeta privada y una sesión de usuario normal. No instales sobre una carpeta existente ni sobre el repositorio.

1. Comprueba la procedencia y compara la huella SHA-256 del ZIP con la entregada por quien lo preparó. PowerShell admite Get-FileHash -Algorithm SHA256 seguido de la ruta entre comillas. El ZIP beta local carece de firma de editor.
2. Extrae todo el ZIP a una carpeta de ruta corta. Abre INSTALAR_LISETH.bat y confirma el destino. El predeterminado es %LOCALAPPDATA%\Liseth. Si existe, elige otra carpeta.
3. Espera a que terminen la preparación de las bibliotecas locales, la comprobación de dependencias, la inicialización de SQLite y la prueba de la API. No hace falta Internet.
4. En el panel, pulsa **Empezar sin conexión**. Para volver más tarde, usa LISETH.bat en la carpeta instalada. Puedes crear un acceso directo a ese archivo.

Para comprobar requisitos sin instalar, desde el paquete extraído ejecuta `py -3.14 -I -B tools\liseth_setup.py --check`. La instalación desatendida para pruebas acepta `--silent --destination "C:\ruta\nueva"`. Elige una ubicación privada que no exista.

Si falla, conserva el mensaje y la carpeta. El marcador .installing impide iniciar una instalación incompleta. No lo borres para intentar activarla. Comprueba permisos, rutas, espacio y versión de Python. Vuelve a extraer el paquete íntegro y prueba en una carpeta nueva. El entorno instalado depende del Python base. Evita moverlo.

## Retirada

Detén el servicio. En Versiones elige **Retirar instalación** y confirma. Se mueve el código inventariado a retired-… dentro de la misma carpeta. Se conservan datos, entorno virtual, habilidades y personalizaciones. Es una desactivación reversible que no libera espacio ni borra historial. Para volver a utilizar los datos, usa BACKUP_AND_RECOVERY.md con una copia verificada. No hay servicio de Windows ni registro de inicio automático que quitar.
