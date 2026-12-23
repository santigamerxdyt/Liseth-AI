# Seguridad de Red Confianza Cero — LISETH

## Primitivas Criptográficas Estándar (`cryptography 48.0.0`)

- **Identidad por dispositivo:** par **Ed25519** (firma/autenticación mutua) + par **X25519** (intercambio ECDH). Cada nodo deriva su `node_id = "node_" + sha256(ed25519_pub)[:16]`.
- **Claves en reposo:** cifradas dentro de `data/network.sqlite3` usando `app.core.crypto.encrypt` (AES-256-GCM). Las APIs públicas nunca exponen claves privadas.
- **Cifrado extremo a extremo (E2E) en sincronización:** `X25519` → `HKDF-SHA256` (`info="liseth-net-e2e-v1::<context>"`) → `AES-256-GCM` con nonce aleatorio de 12 bytes y AAD vinculado al emisor, contexto y versión de protocolo.
- **Firma mutua por solicitud HTTP:** sobre cadena canónica `METHOD\nPATH\nTIMESTAMP\nNONCE\nNODE_ID\nTOKEN_VERSION\nBODY_SHA256\nCORRELATION_ID`.

## Controles Obligatorios

1. **Denegación predeterminada:** todo acceso `/api/network/peer/*` falla con `401` si falta cualquier cabecera, el protocolo no es `1`, el reloj se desvía > 300 s, el nodo no existe, está pausado/revocado, la firma falla o `token_version` no coincide.
2. **Defensa anti-replay:** la verificación Ed25519 ocurre **antes** de registrar el nonce en `net_nonces` (previene agotamiento de nonces por atacantes). Un nonce reutilizado devuelve `401`.
3. **Límite de tráfico por nodo:** ventana deslizante configurable (`node_rate_limit_rpm`, 120 por defecto).
4. **No exposición pública:** `settings.LOCAL_ONLY` permanece activo por defecto. Rutas `/api/network/*` están en `HOST_ONLY_PREFIXES` (exclusivas del propietario). Solo `/api/network/peer/*` admite IPs no loopback si se activa explícitamente `LISETH_NETWORK_ACCEPT_PEERS=true`.
5. **Restricciones móviles:** `MOBILE_FORBIDDEN_PERMISSIONS = {"ADMINISTRATIVE"}` se aplica al emitir códigos, aprobar dispositivos y actualizar permisos.
6. **Autorización local en el ejecutor:** un nodo remoto nunca confía en el origen para saltarse permisos; re-evalúa `authorize_node_action` localmente antes de leer/sincronizar/ejecutar.
7. **TLS fuera de loopback:** `validate_peer_endpoint` bloquea `http://` hacia direcciones no loopback salvo activación consciente de `allow_insecure_private_http` (solo sobre VPN privada cifrada como Tailscale/WireGuard).
