"""
NFC & Contactless Payment Action for JARVIS / Liseth.
Entrypoint for NFC tag reading, writing, contactless payments, and transaction history.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from app.services.nfc_service import nfc_service
from app.services.invoice_service import invoice_service

logger = logging.getLogger("jarvis.nfc_action")



def nfc_action(parameters: Optional[Dict[str, Any]] = None) -> str:
    """
    Synchronous entrypoint for NFC & Contactless operations.
    Handles:
      - 'status': reports capabilities and hardware state
      - 'payment_request' / 'cobro': creates a tokenized contactless payment payload
      - 'beam_vcard' / 'tarjeta': creates digital contact card for NFC beaming
      - 'read_tag' / 'leer': processes a tag or simulated tap
      - 'history' / 'historial': returns recent contactless ledger entries
      - 'clear_history': resets the ledger
    """
    params = parameters or {}
    action = params.get("action", "status").lower().strip()

    try:
        if action in ["status", "estado", "info"]:
            st = nfc_service.get_status()
            return nfc_service.format_status_report(st)

        if action in ["payment_request", "cobro", "pago", "pay", "crear_cobro"]:
            amount = float(params.get("amount") or 0.0)
            currency = str(params.get("currency") or "COP").upper()
            if amount <= 0:
                return "Señor Santiago, por favor especifique un monto mayor a cero para el cobro contactless."

            return (f"Solicitud sin enviar por {currency} {amount:,.2f}. "
                    "Usa el panel NFC para iniciar una operación en Stripe Terminal de pruebas. "
                    "No hay pago confirmado.")

        if action in ["beam_vcard", "vcard", "tarjeta", "contacto", "compartir_contacto"]:
            name = str(params.get("name") or "Santiago")
            role = str(params.get("role") or "Administrador de Empresas / CEO")
            org = str(params.get("organization") or "Universidad Nacional de Colombia - Sede Palmira")
            phone = str(params.get("phone") or "+57 300 000 0000")
            email = str(params.get("email") or "santiago@unal.edu.co")
            url = str(params.get("url") or "https://github.com/santigamerxdyt/Liseth-AI")

            res = nfc_service.create_vcard_payload(
                name=name,
                role=role,
                organization=org,
                phone=phone,
                email=email,
                url=url
            )
            return (
                f"### 📇 Tarjeta de Contacto Digital (vCard) Lista para Transmitir (Beam)\n"
                f"- **Nombre**: {name}\n"
                f"- **Cargo**: {role}\n"
                f"- **Organización**: {org}\n"
                f"- **Enlace de Contacto**: {url}\n\n"
                f"Contacto preparado en memoria. Usa el panel NFC para revisar y confirmar la escritura."
            )

        if action in ["read_tag", "leer", "escanear", "tap", "simular_tap"]:
            if not params.get("records") or params.get("simulated") or action == "simular_tap":
                return "Inicia la lectura física desde el panel NFC."
            text = params.get("text") or params.get("raw_text")
            records = params.get("records")
            simulated = bool(params.get("simulated", False))

            res = nfc_service.process_incoming_tap(
                raw_text=text,
                records=records,
                simulated=simulated
            )
            return (
                f"### 📶 Registros NDEF proporcionados al asistente\n"
                f"- **ID de Operación**: `{res['id']}`\n"
                f"- **Tipo de Carga**: `{res['type'].upper()}`\n"
                f"- **Resumen**: {res['summary']}\n"
                f"- **Estado**: `{res['status']}`\n"
                f"- **Datos Extraídos**: `{json.dumps(res['extracted_data'], ensure_ascii=False)}`"
            )

        if action in ["history", "historial", "ledger", "transacciones"]:
            limit = int(params.get("limit") or 10)
            items = nfc_service.get_ledger(limit=limit)
            if not items:
                return "No hay transacciones registradas en el libro contable de contacto NFC actualmente, señor Santiago."

            lines = ["### 📜 Historial de Transacciones Contactless (NFC)"]
            for it in items:
                lines.append(
                    f"- **[{it.get('created_at', '')[:19]}]** `{it.get('id', '')}` | Tipo: `{it.get('type', '')}` | Estado: `{it.get('status', '')}` | {it.get('concept', it.get('summary', ''))}"
                )
            return "\n".join(lines)

        if action in ["clear_history", "limpiar_historial", "reset_ledger"]:
            res = nfc_service.clear_ledger()
            return f"Operación completada: {res['message']}"

        if action in ["invoice", "factura", "facturar", "crear_factura", "recibo"]:
            client = str(params.get("client") or params.get("client_name") or "Cliente Particular")
            client_id = str(params.get("client_id") or "222222222222")
            amount = float(params.get("amount") or 0)
            if not 0 < amount < 1e12:
                return "Especifica el importe del borrador."
            concept = str(params.get("concept") or params.get("description") or "Servicios Profesionales de Administración")
            tax_rate = float(params.get("tax_rate") if params.get("tax_rate") is not None else 0.19)
            currency = str(params.get("currency") or "COP").upper()
            method = str(params.get("method") or "Sin confirmar")
            nfc_tx = params.get("nfc_tx_id")

            items = [{
                "description": concept,
                "quantity": 1,
                "unit_price": amount
            }]

            inv = invoice_service.generate_invoice(
                client_name=client,
                client_id=client_id,
                items=items,
                tax_rate=tax_rate,
                currency=currency,
                payment_method=method,
                nfc_tx_id=nfc_tx
            )
            return invoice_service.format_invoice_markdown(inv)

        if action in ["convert", "divisas", "crypto", "calcular_divisas", "cambio"]:
            amount = float(params.get("amount") or 1.0)
            from_c = str(params.get("from_currency") or params.get("from") or "USD").upper()
            to_c = str(params.get("to_currency") or params.get("to") or "COP").upper()

            res = nfc_service.convert_currency(amount, from_curr=from_c, to_curr=to_c)
            return (
                f"### 💱 Conversión de Divisas & Criptoactivos\n"
                f"- **Monto Original**: `{res['amount']:,.4f} {res['from_currency']}`\n"
                f"- **Resultado Convertido**: **`{res['converted_amount']:,.4f} {res['to_currency']}`**\n"
                f"- **Tasa de referencia fija, sin cotización en vivo**: `1 {res['from_currency']} = {res['exchange_rate']:,.4f} {res['to_currency']}`\n"
                f"- **Sello de Tiempo**: `{res['timestamp'][:19]}`"
            )

        if action in ["badge", "security_key", "llave", "desbloqueo", "credencial"]:
            uid = str(params.get("uid") or params.get("badge_uid") or "")
            if not uid.strip():
                return "Falta el identificador de la etiqueta."
            sub_action = str(params.get("sub_action") or "verify").lower()
            if sub_action in ("enroll", "registrar"):
                label = str(params.get("label") or "Credencial de Santiago")
                b = nfc_service.enroll_security_badge(uid, label=label)
                return f"Etiqueta NFC de sesión '{b['label']}' (UID: `{b['id']}`) registrada exitosamente."
            else:
                ver = nfc_service.verify_security_badge(uid)
                return f"Verificación de credencial NFC: {ver['message']} (Autorizado: `{ver['authorized']}`)"

        if action in ["dynamic_link", "enlace_dinamico", "crear_enlace_nfc"]:
            short_code = str(params.get("short_code") or f"link-{params.get('title', 'nfc')[:10]}").lower().strip()
            title = str(params.get("title") or "Enlace Dinámico NFC")
            url = str(params.get("url") or params.get("destination_url") or "https://liseth.ai")
            l = nfc_service.create_dynamic_link(short_code=short_code, title=title, destination_url=url)
            return (
                f"### 🔗 Enlace Dinámico NFC Creado\n"
                f"- **Código Corto**: `{l['short_code']}`\n"
                f"- **Título**: {l['title']}\n"
                f"- **Destino**: {l['destination_url']}\n"
                f"Puede actualizar el destino desde la plataforma sin reprogramar la etiqueta física."
            )

        if action in ["ai_trigger", "smart_tag", "etiqueta_ia"]:
            agent_id = str(params.get("agent_id") or "jarvis_productivity")
            prompt = str(params.get("prompt") or "Iniciar sesión de trabajo")
            trig = nfc_service.create_ai_trigger_payload(agent_id=agent_id, prompt_template=prompt)
            return (
                f"### 🤖 Disparador IA NFC Generado (Smart AI Tag)\n"
                f"- **Agente**: `{trig['agent_id']}`\n"
                f"- **Prompt**: {trig['prompt']}\n"
                f"- **ID**: `{trig['id']}`\n"
                f"Contenido preparado en memoria. No se grabó ni se ejecutó el agente."
            )

        return (
            f"Acción NFC '{action}' no reconocida. Opciones disponibles: "
            f"'payment_request', 'beam_vcard', 'read_tag', 'dynamic_link', 'ai_trigger', 'invoice', 'convert', 'badge', 'history', 'status'."
        )


    except Exception as e:
        logger.error(f"Error in nfc_action: {e}", exc_info=True)
        return f"Error ejecutando operación NFC/Contactless: {str(e)}"
