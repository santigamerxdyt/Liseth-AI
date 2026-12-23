# Liseth Backup & Recovery

Las copias se guardan en data/backups/liseth. Usa una cuenta privada de Windows. La protección por bloques usa [DPAPI de Windows](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) y verificación SHA-256. La recuperación depende de la misma cuenta y normalmente del mismo equipo. Una copia en el mismo disco no cubre la pérdida del disco ni de las claves de la cuenta.

Se incluyen bases SQLite coherentes, conversaciones, memoria, tareas, objetivos, configuración, secretos protegidos, tokens, habilidades y documentos gestionados. No se copian carpetas externas autorizadas, modelos, cachés, registros, el entorno Python ni el código general. Guarda aparte el instalador verificado.

## Crear y comprobar

Detén Liseth para una copia manual. Abre Copias, elige completa o incremental, consulta el inventario y verifica el identificador. La primera incremental puede convertirse en completa. Las incrementales reutilizan bloques de otras copias. Conserva la colección entera. No hay purga automática. Si autorizas las copias programadas, se comprueba cada hora la última fecha UTC mientras funciona el servicio. Hay copias previas a la activación de versiones y a la migración de una base existente.

## Recuperar

En Copias selecciona el identificador y un componente o todo. Elige el directorio padre de una carpeta nueva, fuera de la instalación. Se descifran y validan los bloques y se comprueba SQLite. Restringe el acceso al resultado, que contiene datos recuperados en claro. Este paso extrae archivos y deja intacta la instalación original.

Para comprobar y abrir una copia completa en una instalación independiente, detén la original. En el paquete extraído ejecuta en PowerShell, sustituyendo los tres valores siguientes.

```powershell
py -3.14 -I -B tools\liseth_setup.py --destination "C:\ruta\nueva" --from-installation "C:\ruta\original" --backup-id "IDENTIFICADOR"
```

El instalador usa las bibliotecas del paquete, restaura bajo bloqueo y comprueba perfil, almacén de secretos, migración y arranque real. Ante conflicto con una habilidad distribuida, falta de credenciales locales o carpeta autorizada ausente, conserva la original y revisa la causa. Revisa permisos antes de guardar el perfil recuperado. Compara historial, memoria y tareas pendientes. Conserva la instalación original mientras validas el resultado.
