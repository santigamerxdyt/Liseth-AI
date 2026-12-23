# Entrega y recuperación local

La integración se prepara en una rama de trabajo separada. Se valida con la copia temporal de `tools/verify_local.py --extended --strict-warnings`, se comprueba sincronización del panel y se verifica el conjunto de dependencias con `tools/quality_gate.py`. El archivo de proyectos usa SQLite y versión interna 1. Se crea a demanda. Una versión desconocida se rechaza. No hay migración destructiva de la base principal ni cambios automáticos de configuración.

## Copia de proyectos

Desde una terminal del proyecto, con el entorno de Liseth y una carpeta privada de destino ya existente, utiliza nombres nuevos. Ejemplo para la ruta de datos predeterminada

```powershell
python tools/project_recovery.py backup data/projects.sqlite3 copias/proyectos-v1.sqlite3
```

Conserva la huella SHA-256 en una ubicación independiente y protegida. El programa abre el origen en lectura y usa la [API de respaldo de SQLite](https://sqlite.org/backup.html). Valida versión, integridad, tablas, revisión de las fichas y referencias. Se eliminan las claves de informe de la copia. La copia contiene información privada en claro. Elige una unidad cifrada.

## Recuperación aislada

```powershell
python tools/project_recovery.py restore copias/proyectos-v1.sqlite3 copias/recuperado.sqlite3 --sha256 $huellaGuardada
```

El destino debe estar libre. Restaurar incrementa revisiones y cancela solicitudes pendientes. Abre el resultado en una instalación de prueba, compara proyectos y tareas y repite las pruebas de flujos. Una sustitución en servicio requiere una ventana de mantenimiento, copia independiente del estado actual y aprobación expresa. El programa nunca sustituye la base activa. Para revertir código, prepara la versión base `974926a` en otra carpeta y comprueba compatibilidad antes de activarla. Mantén las configuraciones locales fuera del intercambio. Evita restablecer el directorio de trabajo con cambios propios.

Alcance de la prueba de restauración en `test_project_recovery`, con datos ficticios y rechazo de destino existente y huella errónea. Esta herramienta cubre únicamente proyectos. No recupera documentos originales, base comercial, credenciales, modelos, configuración ni historial del navegador.
