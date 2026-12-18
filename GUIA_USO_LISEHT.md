# Guía Rápida de Operación • Liseth AI v4.0

Guía práctica de uso diario para conversar por voz o texto, ajustar la personalidad, gestionar archivos, analizar código y mantener a Liseth estable 24/7.

---

## 1. Inicio Rápido
- **Modo Web:** Ejecuta `INICIAR_WEB.bat` o `.\.venv\Scripts\python.exe run.py --no-browser` y abre `http://127.0.0.1:8000`.
- **Modo Escritorio:** Ejecuta `INICIAR_ESCRITORIO.bat` o `iniciar_liseth.bat`.
- **Modo Libre vs Cuentas:** `access-mode.js` (`freeAccess: true`) permite acceso directo en tu equipo local sin cuentas ni pasarelas comerciales.

---

## 2. Centro de Control en la Interfaz (`🩺`)
En la barra superior del Cyber-HUD tienes acceso directo sin saturar la pantalla:
1. **Indicador de Micrófono y Voz en vivo:** Muestra en todo momento si el micrófono está activo (punto rojo), si Liseth está procesando o si está hablando (punto verde), sincronizado mediante SSE (`/api/voice/events`).
2. **Selector rápido de Personalidad:** Cambia entre **Auto** (detección contextual) y los 9 perfiles disponibles (`Profesional`, `Técnica`, `Amistosa`, `Creativa`, `Divertida`, `Dulce`, `Juguetona`, `Académica`, `Ejecutiva`).
3. **Panel deslizante (`🩺`):** Reúne 5 pestañas operativas:
   - **Monitor 24/7:** Salud por subsistemas, errores recientes redactados, propuestas de mejora y botón manual de Watchdog.
   - **Personalidad:** Ajuste fino de perfil, tono, creatividad, formalidad, nivel de detalle y proyecto activo.
   - **Memoria:** Búsqueda, creación y eliminación en las 8 memorias especializadas (largo plazo, corto plazo con expiración, preferencias, proyecto aislado, técnica, pendientes e historial).
   - **Voz & Mic:** Selección de voz femenina, volumen (`0.0 - 1.0`), velocidad, tono, calibración de ruido ambiente y botón **Probar Voz**.
   - **Código:** Mapa de arquitectura, validación sintáctica multilenguaje, análisis de tracebacks de Python y ejecución de `pytest`.

---

## 3. Voz, Micrófono e Interrupción (Barge-In)
- **Voz local gratuita por defecto:** Usa `Microsoft Helena Desktop` mediante Windows SAPI5 sin requerir internet ni claves externas.
- **Voz online opcional:** Puedes seleccionar `Dalia Neural` o `Salomé Neural` (`edge-tts`) si cuentas con conexión a Internet.
- **Solo una voz activa:** `LisethAudioManager` impide locuciones simultáneas y deduplica frases repetidas. Puedes detener el habla al instante desde el botón de pausa/silencio o diciendo *"cállate"*, *"silencio"* o *"detente"*.

---

## 4. Archivos, Automatización y Confirmaciones Seguras
- **Formatos soportados:** TXT, MD, PDF, DOCX, XLSX, CSV/TSV, PPTX, JSON, YAML, XML, TOML/INI/CFG, código (Python, JS/TS, HTML, CSS, Java, C/C++, SQL), imágenes, audio, vídeo (si `ffmpeg` está en PATH) y listado de ZIP/TAR.
- **Formatos antiguos (`.doc`, `.xls`, `.ppt`):** Liseth detecta el formato binario heredado, lo informa claramente y recomienda convertir una copia a `.docx`, `.xlsx` o `.pptx`.
- **Capas de permisos:** Lectura directa autorizada; escritura, ejecución de programas, acciones sensibles (Google Workspace, mensajes) y borrados requieren confirmación explícita antes de ejecutarse.

---

## 5. Integraciones Externas (Google Workspace / APIs)
- Para usar Gmail, Google Calendar, Google Tasks y Google Drive reales configura `GOOGLE_CLIENT_ID` y `GOOGLE_CLIENT_SECRET` en `.env` y autoriza tu cuenta desde `/api/google/auth-url`.
- Si aún no has autorizado OAuth2, Liseth **nunca fingirá** haber enviado correos ni creado eventos: te indicará exactamente qué autorización falta.
