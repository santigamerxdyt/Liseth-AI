# Inteligencia contextual

En Personalidad se puede ajustar cercanía, humor y nivel técnico junto a los controles anteriores. Los cambios se validan y se guardan mediante sustitución de archivo temporal. Una consulta que solo declare la extensión conserva los demás valores del perfil. Se añaden instrucciones para evitar aperturas repetidas y emociones fingidas. Estas preferencias orientan al motor, sin garantizar su obediencia. La voz, velocidad, volumen y tono siguen en el panel de voz.

## B · Decisión

El chat usa `context_for` en `app/services/intelligence.py`. Primero se verifica si la sesión es del propietario. El proyecto explícito tiene precedencia sobre el perfil. Las consultas de cuentas normales no leen notas, archivos de identidad ni la configuración del propietario. El motor de memoria aplica la misma selección que las notas. Una mención en texto no concede permisos. Las memorias globales autorizadas siguen siendo globales.

Las reglas de intención distinguen seguimiento, automatización, investigación, incidencia, modificación, creación, objetivo, pregunta y orden. Las dimensiones de trabajo, técnica, estudio y preferencias pueden coexistir. Se recuperan hasta 32 notas recientes, se descartan patrones de credenciales y se priorizan coincidencias. Las discrepancias se detectan en pares de clave y valor. Un seguimiento sin contexto válido genera una instrucción de aclaración. No hay resolución semántica universal de contradicciones.

Las comprobaciones de respuesta indican si hay texto, bloques de código cerrados, errores explícitos de herramientas, respeto de formatos breves y presencia de enlaces cuando procede. Un enlace no acredita exactitud. La memoria de observaciones contiene hasta 256 registros del proceso sin mensajes. Para comparar dos motores locales se exigen al menos tres observaciones por intención y motor. Se ordenan según proporción de comprobaciones cumplidas y latencia media de las últimas veinte. Se respetan proveedor forzado, permisos y orden de los proveedores externos. Con un solo modelo local elegible no hay comparación automática.

El cálculo entero directo acepta únicamente dos enteros y suma, resta o multiplicación en peticiones explícitas de respuesta numérica. Nunca evalúa código del usuario. La agrupación en vuelo exige identidad y contexto equivalentes y se omite al usar credenciales externas de cuentas. El resumen de la clave incluye instrucción, historial, identidad, modo, proyecto, conversación y configuración del proveedor. Las cadenas de acceso no se guardan en los informes.

## Evidencia

Los dos controles que fallaron inicialmente pasaron tras aislar contexto y sesión. La selección se validó en `test/test_evolution.py`. Véase el [protocolo de evaluación](AGENT_EVALUATION_FRAMEWORK.md).
