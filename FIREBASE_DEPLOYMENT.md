# Despliegue y Emuladores Firebase — LISETH 8.0

## Pruebas Locales con Emulator Suite (Sin Coste)

**Requisito local:** Java JDK **11/17+** (el entorno actual tiene Java 8 instalado en `C:\Program Files (x86)\Common Files\Oracle\Java\java8path\java.EXE`) y `firebase-tools` (`firebase.cmd`).

```powershell
# Desde fuera del sandbox si PowerShell bloquea firebase.ps1:
firebase.cmd emulators:start --only auth,firestore,storage,functions --project liseth-saas-ai
```

## Despliegue a Nube (Requiere Autorización Explícita)

1. Autenticarse mediante `GOOGLE_APPLICATION_CREDENTIALS` o `FIREBASE_TOKEN` (nunca pegar secretos en chat ni subirlos a Git).
2. Revisar diferencias de reglas y plantilla `remoteconfig.template.json`.
3. Desplegar únicamente reglas gratuitas primero si el proyecto está en Spark:
   ```powershell
   firebase.cmd deploy --only firestore:rules,storage --project liseth-saas-ai
   ```
4. **No desplegar `functions`** sin confirmar que el plan **Blaze** y las alertas de presupuesto están aprobados por el propietario.
