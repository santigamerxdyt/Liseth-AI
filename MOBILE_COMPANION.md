# Aplicación Móvil y Dispositivos Personales — Diseño y Limitaciones

**Estado actual:** arquitectura de contrato y seguridad **implementada en backend**; aplicación nativa Android/iOS **NO IMPLEMENTADA** (requiere SDK Android Studio / Xcode y cuentas de distribución/push).

## Restricciones Reales por Plataforma

| Capacidad | Android | iOS | Enfoque realista en LISETH |
| --- | --- | --- | --- |
| Ejecución continua en segundo plano | Restringida por Doze / App Standby | Muy restringida por el SO | Sincronización oportunista al abrir + tareas en el Hub PC. |
| Escucha de voz continua | Requiere Foreground Service visible | Bloqueada en background salvo excepciones | Captura bajo demanda al pulsar botón en la app. |
| Notificaciones push | FCM (requiere credenciales externas) | APNs (requiere cuenta Apple Developer) | Bandeja de pull seguro mientras no exista relay push. |
| Automatización de escritorio | No aplica | No aplica | Solo consulta, aprobación, chat y revisión de proyectos. |

## Controles de Seguridad Móvil Ya Soportados

- Tipo `mobile` bloqueado permanentemente contra el permiso `ADMINISTRATIVE` (`MOBILE_FORBIDDEN_PERMISSIONS`).
- Flujo de vinculación mediante código temporal (`liseth-pair://v1?...`) y aprobación explícita en el PC principal.
- Revocación y desconexión inmediata desde el panel **Red 2.0** (`POST /api/network/nodes/{id}/revoke`), invalidando sesiones y futuras firmas.
- Acceso recomendado actual: interfaz web móvil responsiva existente (en red privada local/VPN cuando el propietario habilite acceso controlado) sin prometer funciones nativas no compiladas.
