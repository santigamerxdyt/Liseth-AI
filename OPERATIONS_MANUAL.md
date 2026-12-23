# Operación local

Abre LISETH.bat desde la instalación. El panel permite iniciar y detener el servidor, consultar tareas y revisar servicios. Cerrar el panel deja el servicio en ejecución. El estado se contrasta con el identificador de la instancia y la API local. Nunca detengas procesos ajenos que estén usando un puerto.

Para soporte abre PowerShell en la instalación. El comando base es `.\.venv\Scripts\python.exe -I -B tools\liseth_admin.py` seguido de la operación.

| Necesidad | Operación |
| --- | --- |
| Consultar | status, profile, diagnose, incidents, update-status |
| Arrancar o detener | serve --browser, stop |
| Probar el arranque sin servicios externos | probe |
| Configurar con valores iniciales | configure offline |
| Revisar el mantenimiento | maintain |
| Copias | backup, backup --incremental, backups, verify ID, restore ID DESTINO |
| Soporte | support INFORME.zip |
| Esquema | migrate |
| Versiones | check-update ARCHIVO, update ARCHIVO --approve, rollback --approve, recover-update |
| Desactivar y conservar datos | retire --approve |

Ejecuta mantenimiento, migraciones, restauraciones, copias manuales y cambios de versión con el servicio detenido. Supervisa espacio, integridad y tareas antiguas. El mantenimiento compara versiones instaladas con el inventario, limpia caché caducada en memoria y rota incidencias. No consulta el catálogo público de nuevas versiones. No actualiza dependencias ni elimina archivos de usuario. Revisa manualmente la conservación de copias y los permisos de carpetas.

Ante interrupciones revisa procesos y registro antes de repetir tareas. Si el panel no abre, conserva la carpeta completa. No elimines marcadores, claves ni registros de recuperación. Utiliza el instalador verificado en otra ubicación y el procedimiento de BACKUP_AND_RECOVERY.md.
