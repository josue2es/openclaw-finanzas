#!/usr/bin/env python3
"""
sync_correos.py — Sincroniza correos de bancos y facturas electrónicas a la DB de finanzas.

Procesa dos tipos de correo:
1. Notificaciones de compra con tarjeta (BAC, Agrícola, Cuscatlán, Promerica)
2. Facturas electrónicas DTE (JSON adjunto de establecimientos)
3. Abonos/pagos de tarjeta vía Transfer365 o Banca Móvil (doble entrada)

Cruza facturas con notificaciones bancarias por monto ± fecha.
Evita duplicados verificando contra la DB existente.

Uso:
    python3 sync_correos.py              # Procesa desde hace 3 días
    python3 sync_correos.py --days 7     # Procesa desde hace 7 días
    python3 sync_correos.py --dry-run    # Solo reporta, no inserta
"""

import argparse
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
from datetime import datetime, date, timedelta
from html.parser import HTMLParser

from tecnologia import TECH_CATEGORIAS, detectar_proveedor

# ─── Config ───────────────────────────────────────────────────────────────────

DB_PATH = "/home/hermes/finanzas/finanzas.db"
DAYS_BACK_DEFAULT = 3

# Mapeo de últimos 4 dígitos de tarjeta → tipo_abono_id en la DB
CARD_MAP = {
    "1721": {"tipo_abono_id": 6, "banco": "Agrícola Black"},
    "8831": {"tipo_abono_id": 12, "banco": "Cuscatlán Signature"},
    "7920": {"tipo_abono_id": 4, "banco": "Cusca Platinum"},
    "5768": {"tipo_abono_id": 3, "banco": "BAC Black"},   # corregido 2026-09-24: 5768 = BAC Black
    "8927": {"tipo_abono_id": 2, "banco": "BAC Super"},   # corregido 2026-09-24: 8927 = BAC Super
    "1635": {"tipo_abono_id": 7, "banco": "Promerica Platinum"},
    "5641": {"tipo_abono_id": 13, "banco": "Credisiman"},
}

# Alias de métodos de pago en Google Pay / Google Play (nicknames → últimos 4 dígitos)
PAYMENT_METHOD_ALIASES = {
    "cuscablack": "8831",
    "cuscasignature": "8831",
    "cuscatlansignature": "8831",
    "cuscaplatinum": "7920",
    "bacblack": "5768",
    "bacsuper": "8927",
    "agricolablack": "1721",
    "promericaplatinum": "1635",
    "credisiman": "5641",
}

# Remitentes de notificaciones bancarias de compra
BANK_SENDERS = {
    "notificacionesbancoagricola": "agricola",
    "bancocuscatlan": "cuscatlan",
    "promericaotp": "promerica",
    "baccredomatic": "bac",
    "alertas": "bac_alert",
    "credisiman": "credisiman",
}

# Remitentes de facturas electrónicas
FACTURA_SENDERS = [
    "farmavalue", "labanaliza", "cimro", "claro", "aes", "acatha",
    "radasa", "cinepolis", "acacasemersa", "escalón", "escalon",
    "basagoitia", "dte", "facturacion", "facturaelectronica",
    "notificacion de factura",
]

# Palabras clave de promociones para filtrar (no son transacciones)
PROMO_KEYWORDS = [
    "off", "descuento", "promoción", "promo", "millones", "multipuntos",
    "estafa", "seguridad", "sesión", "desembolso", "extra ya", "préstamo",
    "membresía", "solicitud", "paquete", "goles", "open house", "wallet",
    "gasolineras", "restaurante", "kuzko", "speed", "casa cuscatlán",
    "tasa preferencial", "autopago", "pin", "partido", "ingreso a",
    "nuevo ingreso", "código otp", "codigo otp", "alerta de inicio",
    "cierre de sesión", "honda", "st. jack", "pedidos ya",
    "tus bebidas", "camasuena", "bienes raíces", "vivienda",
    "combo futbolero", "minicuotas", "rendimiento", "futbolero",
    "consulta por tus", "whatsapp", "combos", "traslada tus compras",
    "mejores promociones", "centro de ayuda", "impulsando",
    "apertura", "goal", "golazo", "súper app",
    "credito personal", "crédito personal", "depósito a plazo", "vacaciones",
    "nuevo hogar", "mantenimiento", "protección digital", "mes gratis",
    "tarjeta de crédito ideal", "traslada", "bono adicional", "cusca cuotas",
]

# Pistas de que un correo podría ser transaccional (para la red de seguridad REVISAR)
TRANSACTION_HINTS = [
    "$", "usd", "monto", "transacci", "voucher", "pago", "compra",
    "autoriz", "abono", "cargo", "venta", "factura", "dte",
    "comprobante", "retiro", "transfer", "tarjeta", "crédito", "credito",
    "liquidacion", "remesa", "deposito", "depósito",
]

# Asuntos de ruido de sistema que NO se reportan aunque vengan de bancos
IGNORE_SUBJECTS = [
    "inicio de sesión", "inicio de sesion", "ingreso a tu súper app",
    "nuevo ingreso", "contraseña", "password", "código", "codigo", "otp",
    "estado de cuenta", "alerta prf", "encuesta", "survey", "rate your",
    "cambio de contraseña", "bienvenid", "gracias por aperturar",
    "hojas de liquidacion", "contrato cuenta digital", "código para retiro",
    "codigo para retiro",
]

# Remitentes que NUNCA son transacciones (promos, job alerts, recibos que
# duplicarían la notificación bancaria — el banco es la fuente de verdad)
IGNORE_SENDERS = [
    "linkedin", "ebay", "kohl", "wingo", "fragranceoutlet",
    "claro video", "g2a", "best buy", "siman el salvador",
]

# Carpetas además de INBOX que el barrido debe recorrer (2026-10-22): los filtros
# de Gmail archivan correos (p.ej. bancarios) en labels FUERA del INBOX, y un
# barrido solo-INBOX los pierde en silencio. Ajustar si cambian los labels.
SWEEP_FOLDERS = [
    "INBOX",
    "Banco",
    "Comprobantes y Notificaciones",
    "Pagos",
    "Compras",
    "Receipts",
]


def normalize_sender(s: str) -> str:
    """Normaliza remitente para matching: minúsculas, sin acentos, solo alfanumérico.

    Pitfall: himalaya muestra el DISPLAY NAME cuando existe ("Notificaciones Banco
    Cuscatlán") en vez del addr — con espacios y acentos no matchea "bancocuscatlan".
    """
    import unicodedata
    nfkd = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in nfkd if c.isalnum())


# ─── HTML parsing ─────────────────────────────────────────────────────────────

class HTMLStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, data):
        self.text.append(data)

    def get_text(self):
        return " ".join(self.text)


def strip_html(html: str) -> str:
    stripper = HTMLStripper()
    try:
        stripper.feed(html)
    except Exception:
        pass
    text = stripper.get_text()
    return re.sub(r"\s+", " ", text).strip()


# ─── Himalaya helpers ─────────────────────────────────────────────────────────

def himalaya_search(query: str, page_size: int = 100) -> list:
    """Busca correos con himalaya envelope list y devuelve lista de dicts."""
    cmd = f"himalaya envelope list --page-size {page_size} {query}"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)
    return parse_envelope_list(result.stdout)


def parse_envelope_list(output: str) -> list:
    """Parsea la tabla de salida de himalaya envelope list.
    
    Handles subjects containing '|' by splitting on the header pattern
    and using column widths rather than naive pipe-splitting.
    """
    lines = output.strip().split("\n")
    emails = []
    in_table = False
    for line in lines:
        if line.startswith("| ID"):
            in_table = True
            continue
        if not (in_table and line.startswith("|")):
            continue
        if line.startswith("|---"):
            continue
        # Split by | but handle subjects with embedded |
        # The table has 6 columns: empty, ID, FLAGS, SUBJECT, FROM, DATE, empty
        # Strategy: ID is first, DATE is last, FROM is second-to-last,
        # FLAGS is second (often empty), SUBJECT is everything in between
        parts = [p.strip() for p in line.split("|")]
        # Remove only the first and last empty elements (padding from leading/trailing |)
        if parts and parts[0] == "":
            parts.pop(0)
        if parts and parts[-1] == "":
            parts.pop()
        # Now parts should be: [ID, FLAGS, SUBJECT..., FROM, DATE]
        if len(parts) >= 5:
            try:
                email_id = int(parts[0])
                flags = parts[1]
                date_str = parts[-1]
                from_str = parts[-2]
                subject = " | ".join(parts[2:-2])
                emails.append({
                    "id": email_id,
                    "flags": flags,
                    "subject": subject,
                    "from": from_str,
                    "date": date_str,
                })
            except (ValueError, IndexError):
                pass
    return emails


def read_email(email_id: int, folder: str = "INBOX") -> str:
    """Lee un correo y devuelve el texto plano (HTML strippado).

    folder importa: los IDs de himalaya son por carpeta y sin --folder se
    leería otro mensaje con el mismo ID en INBOX (los flags van antes del ID).
    """
    result = subprocess.run(
        f"himalaya message read --folder {shlex.quote(folder)} {email_id}",
        shell=True, capture_output=True, text=True, timeout=25
    )
    body = result.stdout
    # Extraer parte HTML
    if "<#part type=text/html>" in body:
        html = body.split("<#part type=text/html>")[1].split("<#/part>")[0]
    else:
        html = body
    return strip_html(html)


def download_attachments(email_id: int, target_dir: str, folder: str = "INBOX") -> list:
    """Descarga adjuntos de un correo y devuelve lista de rutas (folder = carpeta de origen)."""
    os.makedirs(target_dir, exist_ok=True)
    subprocess.run(
        f"himalaya attachment download --folder {shlex.quote(folder)} "
        f"--downloads-dir {target_dir} {email_id}",
        shell=True, capture_output=True, text=True, timeout=30,
    )
    files = []
    for f in os.listdir(target_dir):
        files.append(os.path.join(target_dir, f))
    return files


# ─── Date helpers ─────────────────────────────────────────────────────────────

def parse_himalaya_date(date_str: str) -> datetime:
    """Parsea el formato de fecha de himalaya: 2026-07-04 14:48-07:00"""
    date_str = date_str.strip()
    try:
        return datetime.fromisoformat(date_str)
    except Exception:
        pass
    # Fallback: cortar zona horaria rara
    try:
        return datetime.fromisoformat(date_str[:19])
    except Exception:
        return datetime.now()


def parse_bank_date(fecha_str: str) -> str:
    """Convierte varios formatos de fecha bancaria a YYYY-MM-DD."""
    fecha_str = fecha_str.strip()
    for fmt in ["%d/%m/%Y %H:%M:%S", "%d/%m/%Y a las %H:%M:%S", "%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M"]:
        try:
            return datetime.strptime(fecha_str, fmt).strftime("%Y-%m-%d")
        except Exception:
            pass
    for fmt in ["%d/%m/%Y", "%Y-%m-%d"]:
        try:
            return datetime.strptime(fecha_str[:10], fmt).strftime("%Y-%m-%d")
        except Exception:
            pass
    return None


def parse_abono_fecha(fecha_raw: str):
    """Normaliza fecha de abono a YYYY-MM-DD. Devuelve None si no parsea."""
    fecha_raw = (fecha_raw or "").strip()
    for fmt in ["%d/%m/%Y %I:%M:%S %p", "%d/%m/%Y %I:%M:%S %p.", "%d/%m/%Y %H:%M:%S",
                "%Y-%m-%d %H:%M:%S"]:
        try:
            return datetime.strptime(fecha_raw, fmt).strftime("%Y-%m-%d")
        except Exception:
            pass
    m = re.search(r"(\d+) de (\w+) de (\d+)", fecha_raw)
    if m:
        meses = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5,
                 "junio": 6, "julio": 7, "agosto": 8, "septiembre": 9,
                 "octubre": 10, "noviembre": 11, "diciembre": 12}
        dia = int(m.group(1))
        mes = meses.get(m.group(2).lower(), 0)
        año = int(m.group(3))
        if mes:
            return f"{año}-{mes:02d}-{dia:02d}"
    return None


# ─── Bank notification parser ─────────────────────────────────────────────────

def parse_bank_notification(body: str, sender: str) -> dict:
    """Extrae info de compra de una notificación bancaria."""
    info = {}
    sender_lower = normalize_sender(sender)

    if "agricola" in sender_lower:
        info["banco"] = "agricola"
        m = re.search(r"USD\s+([\d.]+)", body)
        if m: info["monto"] = float(m.group(1))
        m = re.search(r"tarjeta de crédito\s+(\d+)", body)
        if m: info["tarjeta"] = m.group(1)
        m = re.search(r"en\s+(.+?)\s*(?:\.|\n)", body)
        if m: info["comercio"] = m.group(1).strip()
        m = re.search(r"Fecha/Hora:\s+(\d+/\d+/\d+\s+\d+:\d+:\d+)", body)
        if m: info["fecha_hora"] = m.group(1)

    elif "cuscatlan" in sender_lower:
        info["banco"] = "cuscatlan"
        m = re.search(r"USD\s+([\d.]+)", body)
        if m: info["monto"] = float(m.group(1))
        m = re.search(r"XXXXXXXXXX(\d+)", body)
        if m: info["tarjeta"] = m.group(1)
        # "el día" llega con mojibake ("el d�a") — cortar en "el d"
        m = re.search(r"en\s+(.+?)\s+el d", body)
        if m: info["comercio"] = m.group(1).strip()
        m = re.search(r"el d\S*\s+([\d-]+\s+\d+:\d+)", body)
        if m: info["fecha_hora"] = m.group(1)

    elif "promerica" in sender_lower:
        info["banco"] = "promerica"
        m = re.search(r"Monto:\s*\$\s*([\d.]+)", body)
        if m: info["monto"] = float(m.group(1))
        # After HTML strip, fields are separated by spaces. Stop at "Número" or "Fecha"
        m = re.search(r"Comercio:\s*(.+?)\s+Número de Tarjeta:", body)
        if m: info["comercio"] = m.group(1).strip()
        m = re.search(r"XXXX-XXXX-XXXX-(\d+)", body)
        if m: info["tarjeta"] = m.group(1)
        m = re.search(r"Fecha y hora:\s*(.+?)\s+País de origen:", body)
        if m: info["fecha_hora"] = m.group(1).strip()

    elif "bac" in sender_lower or "alertas" in sender_lower or "credomatic" in sender_lower:
        info["banco"] = "bac"
        if "VENTA US$" in body or "Voucher del Cliente" in body:
            # Formato "Copia del cliente Voucher" (recibo POS de BAC Credomatic)
            m = re.search(r"Total:\s*US\$\s*([\d.]+)", body)
            if m: info["monto"] = float(m.group(1))
            m = re.search(r"VISA\s+\*+(\d+)", body, re.IGNORECASE)
            if m: info["tarjeta"] = m.group(1)
            m = re.search(r"adjunto\.\s*(.+?)\s+VISA\s+\*+", body, re.IGNORECASE)
            if m: info["comercio"] = re.sub(r"\s+", " ", m.group(1)).strip()
            m = re.search(r"([A-Z]{3})\s+(\d{1,2}),\s*(\d{2})\s*-\s*(\d{2}:\d{2})", body)
            if m:
                MESES = {"ENE": 1, "JAN": 1, "FEB": 2, "MAR": 3, "ABR": 4, "APR": 4,
                         "MAY": 5, "JUN": 6, "JUL": 7, "AGO": 8, "AUG": 8, "SEP": 9,
                         "OCT": 10, "NOV": 11, "DIC": 12, "DEC": 12}
                mm = MESES.get(m.group(1).upper())
                if mm:
                    info["fecha_hora"] = f"20{m.group(3)}-{mm:02d}-{int(m.group(2)):02d} {m.group(4)}"
        else:
            m = re.search(r"Visa\s+(\d+)", body)
            if m: info["tarjeta"] = m.group(1)
            m = re.search(r"(\d+/\d+/\d+\s+\d+:\d+)\s+Dólar\s+([\d.]+)\s+(.+?)\s+Aprobado", body)
            if m:
                info["fecha_hora"] = m.group(1)
                info["monto"] = float(m.group(2))
                info["comercio"] = m.group(3).strip()

    elif "credisiman" in sender_lower:
        info["banco"] = "credisiman"
        # "tarjeta *CREDISIMAN CTES. DIAMANTE   5641*" — 4 dígitos seguidos de *
        m = re.search(r"Diamante\s+\*?\s*(\d{4})\*", body, re.IGNORECASE)
        if m: info["tarjeta"] = m.group(1)
        m = re.search(r"USD\s*[\*\$\s]+([\d.]+)", body, re.IGNORECASE)
        if not m: m = re.search(r"USD\s*\$?\s*([\d.]+)", body, re.IGNORECASE)
        if m: info["monto"] = float(m.group(1))
        m = re.search(r"en\s+\*(.+?)\*", body)
        if not m: m = re.search(r"en\s+(.+?)\s+Cualquier", body)
        if m: info["comercio"] = m.group(1).strip()
        m = re.search(r"(\d+/\d+/\d+)", body)
        if m: info["fecha_hora"] = m.group(1)

    return info


# ─── DTE JSON parser ──────────────────────────────────────────────────────────

MESES_ES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
            "julio": 7, "agosto": 8, "septiembre": 9, "octubre": 10,
            "noviembre": 11, "diciembre": 12}


def parse_pago_servicio_promerica(body: str) -> dict:
    """'Notificación de pago de servicio' Promerica (pago desde cuenta de ahorros)."""
    info = {"banco": "promerica"}
    m = re.search(r"pago satisfactoriamente de (.+?), asociada", body, re.IGNORECASE)
    if m: info["comercio"] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"monto de \$([\d.]+)", body)
    if m: info["monto"] = float(m.group(1))
    m = re.search(r"el \w+ (\d+) de (\w+) de (\d{4})", body)
    if m and m.group(2).lower() in MESES_ES:
        info["fecha_hora"] = f"{m.group(3)}-{MESES_ES[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    return info


def parse_retiro_promerica(body: str) -> dict:
    """'Retiro sin tarjeta efectuado correctamente' Promerica (retiro de efectivo)."""
    info = {"banco": "promerica", "comercio": "Retiro sin tarjeta"}
    m = re.search(r"Monto generado\s*\$?\s*([\d.]+)", body)
    if m: info["monto"] = float(m.group(1))
    m = re.search(r"Fecha retiro token\s+(\d{2})/(\d{2})/(\d{4}) (\d{2}):(\d{2}):(\d{2}) ([AP])", body)
    if m:
        hh = int(m.group(4)) % 12 + (12 if m.group(7) == "P" else 0)
        info["fecha_hora"] = f"{m.group(3)}-{m.group(2)}-{m.group(1)} {hh:02d}:{m.group(5)}"
    return info


def parse_payway(body: str) -> dict:
    """'Notificación de Transacción' PayWay (cargo automático a tarjeta Cuscatlán).

    Los cargos exitosos duplican la notificación de compra de Cuscatlán (no se
    insertan). Las DENEGADAS no las notifica el banco → se reportan."""
    info = {"banco": "payway"}
    if "DENEGADA" in body.upper():
        info["denegada"] = True
        m = re.search(r"servicio de (\w+)", body)
        if m: info["comercio"] = m.group(1)
        m = re.search(r"Nombre del Colector(.+?)Número de Teléfono", body)
        if m and not info.get("comercio"):
            info["comercio"] = re.sub(r"\s+", " ", m.group(1)).strip()
        return info
    m = re.search(r"Monto Pagado:\s*\$\s*([\d.]+)", body)
    if m: info["monto"] = float(m.group(1))
    m = re.search(r"Terminación de TarjetaX-(\d+)", body)
    if m: info["tarjeta"] = m.group(1)
    m = re.search(r"Nombre del Colector(.+?)Número de Teléfono", body)
    if m: info["comercio"] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"Fecha de Solicitud:\s*(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})", body)
    if m: info["fecha_hora"] = m.group(1)
    return info


def parse_paypal_income(body: str) -> dict:
    """'Ha recibido un pago' PayPal (ingreso a balance PayPal)."""
    info = {"banco": "paypal"}
    m = re.search(r"recibió \$([\d.]+) USD", body)
    if m: info["monto"] = float(m.group(1))
    m = re.search(r"\n\s*(.+?) le ha enviado", body)
    if m:
        nombre = re.sub(r"[ \t]+", " ", m.group(1)).strip()
        info["comercio"] = f"PayPal · {nombre}"
    else:
        m = re.search(r"([\w áéíóúñÁÉÍÓÚÑ]{3,60}?) le ha enviado", re.sub(r"\s+", " ", body))
        info["comercio"] = f"PayPal · {m.group(1).strip()}" if m else "PayPal recibido"
    return info


def resolve_payment_method(raw: str) -> str:
    """Resuelve un método de pago de Google Play/Payments a últimos 4 dígitos de tarjeta."""
    if not raw:
        return ""
    m = re.search(r"(?:Mastercard|Visa|Amex|American Express|Discover)[-\s•*·]+(\d{4})\b", raw, re.IGNORECASE)
    if m:
        return m.group(1)
    m = re.search(r"[•*·]{2,}\s*(\d{4})\b", raw)
    if m:
        return m.group(1)
    norm = normalize_sender(raw)
    if norm in PAYMENT_METHOD_ALIASES:
        return PAYMENT_METHOD_ALIASES[norm]
    for alias, digits in PAYMENT_METHOD_ALIASES.items():
        if alias in norm:
            return digits
    return ""


def parse_en_date(fecha_raw: str):
    """Parsea fechas en inglés tipo 'Dec 9, 2026' o 'December 9, 2026' a YYYY-MM-DD."""
    fecha_raw = (fecha_raw or "").strip()
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(fecha_raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def parse_google_play(body: str) -> dict:
    """'Your Google Play Order Receipt from ...' (Google Play Store / Google One / AI Pro).

    Cuscatlán no envía alertas bancarias para cargos de Google Play en Cusca Black
    (Mastercard 8831), así que el recibo de Google Play es la fuente de verdad para
    esos pagos. Cuando sí existe alerta bancaria (Promerica/Agrícola), se cruza y
    deduplica sin insertar doble.
    """
    info = {"banco": "google_play", "source": "google_play"}
    m = re.search(r"Total:\s*\$\s*([\d,.]+)", body)
    if m:
        monto = float(m.group(1).replace(",", ""))
        info["monto"] = monto
        if monto <= 0.0:
            info["es_gratis"] = True
            return info

    m = re.search(r"Order date:\s*([A-Za-z]{3,9}\s+\d{1,2},\s*\d{4})", body)
    if m:
        parsed = parse_en_date(m.group(1))
        if parsed:
            info["fecha_hora"] = parsed

    m = re.search(r"Order number:\s*(\S+)", body)
    if m:
        info["order_id"] = m.group(1)

    m = re.search(r"Item\s+Price\s+(.+?)\s+\$[\d,.]+", body)
    if m:
        item = re.sub(r"\s*\(by [^)]+\)\s*$", "", m.group(1).strip()).strip()
        info["item"] = item
        info["comercio"] = f"Google Play — {item}"
    else:
        info["comercio"] = "Google Play"

    m = re.search(
        r"Payment method:\s*(.+?)\s+(?:By subscribing|Questions\?|Manage your|Google Play|Keep this|$)",
        body,
    )
    if m:
        pm_raw = m.group(1).strip()
        info["payment_method_raw"] = pm_raw
        tarjeta = resolve_payment_method(pm_raw)
        if tarjeta:
            info["tarjeta"] = tarjeta

    return info


def parse_google_payments(body: str) -> dict:
    """'Google Cloud Platform & APIs: We've received your payment...' (payments-noreply@google.com)."""
    info = {"banco": "google_payments", "source": "google_payments"}
    m = re.search(r"Your payment of\s*\$\s*([\d,.]+)", body, re.IGNORECASE)
    if m:
        monto = float(m.group(1).replace(",", ""))
        info["monto"] = monto
        if monto <= 0.0:
            info["es_gratis"] = True
            return info

    m = re.search(r"on\s+((?:Visa|Mastercard|Amex|American Express)[^)]{0,30}\d{4})", body, re.IGNORECASE)
    if m:
        tarjeta = resolve_payment_method(m.group(1))
        if tarjeta:
            info["tarjeta"] = tarjeta

    m = re.search(
        r"was applied to\s+(.+?)\s+on\s+([A-Za-z]{3,9}\s+\d{1,2},\s*\d{4})",
        body,
        re.IGNORECASE,
    )
    if m:
        info["comercio"] = m.group(1).strip()
        parsed = parse_en_date(m.group(2))
        if parsed:
            info["fecha_hora"] = parsed
    else:
        info["comercio"] = "Google Cloud Platform & APIs"

    return info


# ─── DTE JSON parser ──────────────────────────────────────────────────────────

def parse_dte_json(filepath: str) -> dict:
    """Parsea un JSON de DTE (factura electrónica de El Salvador)."""
    try:
        with open(filepath, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
    except UnicodeDecodeError:
        # Algunos emisores mandan Latin-1/CP1252 mal declarado
        with open(filepath, "r", encoding="latin-1") as f:
            raw = json.load(f)

    dte = raw.get("dteJson", raw) if isinstance(raw, dict) else raw
    if isinstance(dte, str):
        dte = json.loads(dte)

    ident = dte.get("identificacion", {})
    emisor = dte.get("emisor", {})
    receptor = dte.get("receptor", {})
    resumen = dte.get("resumen", {})

    items = []
    for item in dte.get("cuerpoDocumento", []):
        items.append({
            "descripcion": item.get("descripcion", ""),
            "cantidad": item.get("cantidad", 0),
            "precio": item.get("precioUni", 0) or 0,
            "iva": item.get("ivaItem", 0) or 0,
        })

    pagos = resumen.get("pagos", [])
    pago_codigo = pagos[0].get("codigo") if pagos else None
    pago_monto = pagos[0].get("montoPago") if pagos else None
    total = resumen.get("totalPagar") or resumen.get("montoTotalOperacion") or 0

    return {
        "fecha": ident.get("fecEmi", ""),
        "hora": ident.get("horEmi", ""),
        "codigo_gen": ident.get("codigoGeneracion", ""),
        "emisor_nombre": emisor.get("nombre", "") or "",
        "emisor_comercial": emisor.get("nombreComercial", "") or emisor.get("nombre", "") or "N/A",
        "emisor_nit": emisor.get("nit", ""),
        "receptor": receptor.get("nombre", ""),
        "items": items,
        "total": total,
        "iva": resumen.get("totalIva", 0) or 0,
        "subtotal": resumen.get("subTotal", 0) or 0,
        "condicion": resumen.get("condicionOperacion", None),
        "pago_codigo": pago_codigo,
        "pago_monto": pago_monto,
        "moneda": ident.get("tipoMoneda", "USD"),
    }


# ─── Transfer365 / abono parser ───────────────────────────────────────────────

def parse_transfer365(body: str) -> dict:
    """Extrae info de un abono Transfer365 o Banca Móvil de Promerica."""
    info = {}

    # Transfer365 format
    if "Transfer365" in body or "transferencia" in body.lower():
        m = re.search(r"Monto de la transacción:\s*\$\s*([\d,.]+)", body)
        if m:
            info["monto"] = float(m.group(1).replace(",", ""))
        m = re.search(r"Producto destino:\s+\*+(\d+)", body)
        if m:
            info["tarjeta_destino"] = m.group(1)
        m = re.search(r"Destino:\s+(.+?)\s+Descripción:", body)
        if m:
            info["banco_destino"] = m.group(1).strip()
        m = re.search(r"Descripción:\s+(.+?)\s+Cuenta del debito:", body)
        if m:
            info["descripcion"] = m.group(1).strip()
        m = re.search(r"Fecha y hora:\s+(\d+/\d+/\d+\s+\d+:\d+:\d+\s*[APMapm.]+)", body)
        if m:
            info["fecha_hora"] = m.group(1).strip()
        m = re.search(r"Cuenta del debito:\s+\*+(\d+)", body)
        if m:
            info["cuenta_origen"] = m.group(1)
        # Distinguish card payment vs regular transfer
        m = re.search(r"Tipo de producto:\s+(.+?)\s+Producto destino:", body)
        if m:
            tipo_prod = m.group(1).strip()
            info["tipo_producto"] = tipo_prod
            if "pago de tarjeta" in tipo_prod.lower():
                info["tipo"] = "card_payment"
            else:
                info["tipo"] = "transfer"
        else:
            info["tipo"] = "transfer365"

    # Banca Móvil format (pago a tarjeta propia)
    elif "Banca Movi" in body:
        m = re.search(r"monto de\s*\$\s*([\d,.]+)", body)
        if m:
            info["monto"] = float(m.group(1).replace(",", ""))
        m = re.search(r"tarjeta\s+\*+(\d+)", body)
        if m:
            info["tarjeta_destino"] = m.group(1)
        m = re.search(r"cuenta\s+No\.\s+\*+(\d+)", body)
        if m:
            info["cuenta_origen"] = m.group(1)
        m = re.search(r"(\d+ de \w+ de \d+\s+a\s+las\s+\d+:\d+:\d+\s*[ap]\.?\s*m\.?)", body)
        if m:
            info["fecha_hora"] = m.group(1).strip()
        info["tipo"] = "card_payment"

    # ── Variantes receptoras (el otro banco confirma el abono; dedup las cubre) ──
    if not info.get("monto"):
        # Cuscatlán "Transfer365": abono recibido a TARJETA DE CREDITO XXXXXX8831
        m = re.search(r"TARJETA DE CREDITO XXXXXX(\d+)", body, re.IGNORECASE)
        if m:
            info["tarjeta_destino"] = m.group(1)
            info["tipo"] = "card_payment"
            m2 = re.search(r"Monto:\s*USD\s*([\d,.]+)", body, re.IGNORECASE)
            if m2: info["monto"] = float(m2.group(1).replace(",", ""))
            m2 = re.search(r"Fecha y hora:\s*(\d{2}/\d{2}/\d{4})\s+(\d{2}):(\d{2}):(\d{1,2})\s*([AP])", body, re.IGNORECASE)
            if m2:
                hh = int(m2.group(2)) % 12 + (12 if m2.group(5).upper() == "P" else 0)
                info["fecha_hora"] = f"{m2.group(1)} {hh:02d}:{m2.group(3)}:{int(m2.group(4)):02d}"

    if not info.get("monto"):
        # BAC "Notificación de Crédito Transfer365": abono a su tarjeta ****5768
        m = re.search(r"abono a su tarjeta:\s*\*+(\d+)", body, re.IGNORECASE)
        if m:
            info["tarjeta_destino"] = m.group(1)
            info["tipo"] = "card_payment"
            m2 = re.search(r"Monto:\s*\$\s*([\d,.]+)", body)
            if m2: info["monto"] = float(m2.group(1).replace(",", ""))
            m2 = re.search(r"Fecha de aplicación:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", body)
            if m2: info["fecha_hora"] = m2.group(1)

    if not info.get("monto"):
        # Agrícola "Transfer365 - Notificación de Abono Pago de Tarjeta" (sin n° de tarjeta → 1721)
        if "Abono por Pago de Tarjeta" in body:
            info["tarjeta_destino"] = "1721"
            info["tipo"] = "card_payment"
            m2 = re.search(r"Monto:\s*([\d,.]+)", body)
            if m2: info["monto"] = float(m2.group(1).replace(",", ""))
            m2 = re.search(r"Fecha y hora:\s*(\d{4})(\d{2})(\d{2})\s+(\d{2})(\d{2})(\d{2})", body)
            if m2:
                info["fecha_hora"] = f"{m2.group(1)}-{m2.group(2)}-{m2.group(3)} {m2.group(4)}:{m2.group(5)}:{m2.group(6)}"

    if not info.get("monto"):
        # BAC "Crédito Transfer365" a CUENTA (pago de préstamo/mensualidad, no tarjeta)
        m = re.search(r"abono a su cuenta:\s*\*+(\d+)", body, re.IGNORECASE)
        if m:
            info["tipo"] = "transfer"
            m2 = re.search(r"Monto:\s*\$\s*([\d,.]+)", body)
            if m2: info["monto"] = float(m2.group(1).replace(",", ""))
            m2 = re.search(r"Concepto:\s*(.+?)\s*(?:Banco Origen|$)", re.sub(r"\s+", " ", body))
            if m2: info["descripcion"] = m2.group(1).strip()
            m2 = re.search(r"Fecha de aplicación:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", body)
            if m2: info["fecha_hora"] = m2.group(1)

    if not info.get("monto"):
        # Promerica "Transfer365 recibida": INGRESO a cuenta de ahorro de un tercero
        if "Transfer365 del Banco Central de Reserva recibida" in body:
            flat = re.sub(r"\s+", " ", body)
            m = re.search(r"\$\s*([\d,.]+)\s+(.+?)\s+Transferencia de Fondos", flat)
            if m:
                info["monto"] = float(m.group(1).replace(",", ""))
                info["descripcion"] = f"Transfer365 · {m.group(2).strip()}"
            m2 = re.search(r"(\d{2}/\d{2}/\d{4}) (\d{2}):(\d{2}):(\d{2}) ([AP])M", flat)
            if m2:
                hh = int(m2.group(2)) % 12 + (12 if m2.group(5) == "P" else 0)
                info["fecha_hora"] = f"{m2.group(1)} {hh:02d}:{m2.group(3)}:{int(m2.group(4)):02d}"
            info["tipo"] = "incoming_transfer"

    if not info.get("monto"):
        # Promerica "Proceso de pago realizado exitosamente": pago de tarjeta propia
        m = re.search(r"Pago de tarjeta de crédito \d+\*+(\d{4})", body, re.IGNORECASE)
        if m:
            info["tarjeta_destino"] = m.group(1)
            info["tipo"] = "card_payment"
            m2 = re.search(r"monto de \$\s*([\d,.]+)", body)
            if m2: info["monto"] = float(m2.group(1).replace(",", ""))
            m2 = re.search(r"(\d+ de \w+ de \d{4})", body)
            if m2: info["fecha_hora"] = m2.group(1)

    if not info.get("monto"):
        # Promerica Banca Móvil: transferencia entre cuentas PROPIAS (7475→7575 etc.)
        m = re.search(r"transferencia realizada desde Banca Movil", body, re.IGNORECASE)
        if m:
            flat = re.sub(r"\s+", " ", body)
            m2 = re.search(r"monto de \$\s*([\d,.]+)", flat)
            if m2: info["monto"] = float(m2.group(1).replace(",", ""))
            m2 = re.search(r"aplicado a las cuenta \*+(\d+)", flat)
            if m2: info["cuenta_destino"] = m2.group(1)
            m2 = re.search(r"cargado a cuenta No\. \*+(\d+)", flat)
            if m2: info["cuenta_origen"] = m2.group(1)
            m2 = re.search(r"el \w+ (\d+ de \w+ de \d{4})", flat)
            if m2: info["fecha_hora"] = m2.group(1)
            info["tipo"] = "self_transfer"

    return info


# Emisores cuyas facturas son "por pagar" (servicios públicos, telecom),
# no comprobantes de compra. Se omiten porque NO representan un gasto realizado.
# Solo se contabilizan cuando aparezca el comprobante de pago (notificación bancaria).
SKIP_DTE_EMISORS = [
    "telecom",               # Claro Móvil (CTE TELECOM PERSONAL) y Claro Hogar
                             # (COMPAÑÍA DE TELECOMUNICACIONES EL SALVADOR)
    "claro",                 # Claro (genérico)
    "aes",                   # AES El Salvador (electricidad)
    "caess", "clesa", "deusem",  # Distribuidoras eléctricas (grupo AES)
]


# nombre de categoría tech → categoria_id. Se llena con load_tech_categories(conn) al
# abrir la DB; si queda vacío (DB sin migrar) categorize() usa las reglas de siempre.
TECH_CAT_IDS: dict[str, int] = {}


def load_tech_categories(conn) -> None:
    """Resuelve los IDs de las categorías de Tecnología & IA (creadas por la app al migrar)."""
    TECH_CAT_IDS.clear()
    marks = ",".join("?" * len(TECH_CATEGORIAS))
    try:
        rows = conn.execute(
            f"SELECT nombre, id FROM categorias WHERE nombre IN ({marks})", TECH_CATEGORIAS
        ).fetchall()
    except sqlite3.Error:
        return
    TECH_CAT_IDS.update({nombre: int(cid) for nombre, cid in rows})


def categorize(comercio: str, items_desc: str = "") -> int:
    """Mapea comercio/items a categoria_id en la DB."""
    text = (comercio + " " + items_desc).lower()
    # Proveedores de IA / hosting / voz / TTS primero: sus cargos suelen decir
    # "subscription" y si no caerían en Pagos/Otros.
    tech = detectar_proveedor(text)
    if tech and tech[1] in TECH_CAT_IDS:
        return TECH_CAT_IDS[tech[1]]
    if any(k in text for k in ["farmavalue", "fcia", "farma", "analiza", "imagen",
                                "cimro", "ecocardiograma", "radiolog", "medic"]) \
       or re.search(r"\btac\b", text):
        return 5  # Medicina/Salud (tac con límite de palabra: no matchea "esTACion...")
    if any(k in text for k in ["acsa"]):
        return 5  # Medicina/Salud (seguro médico)
    if any(k in text for k in ["texaco", "gasolina", "estacion"]):
        return 8  # Transporte
    if any(k in text for k in ["xsolla", "mtg", "arena", "magic", "gems", "slay the spire",
                                "nintendo", "steam", "netflix", "disney", "hbo",
                                "spotify", "lifemiles"]):
        return 2  # Entretenimiento
    if any(k in text for k in ["claro", "tigo", "telecom", "movistar", "digicel",
                                "internet residencial", "clesa", "caess", "energia",
                                "energía", "aes "]):
        return 6  # Casa (telecom/utilities)
    if any(k in text for k in ["vip fitness", "gym", "fitness", "entreno", "alex fitness"]):
        return 9  # Personal
    if any(k in text for k in ["price smart", "pricesmart", "super", "selectos"]):
        return 1  # Alimentacion
    if any(k in text for k in ["pampa", "llao llao", "china town", "casa fuego",
                                "filemon", "comida", "restaurante", "n1co"]):
        return 1  # Alimentacion
    if any(k in text for k in ["estacionamientos", "parqueo"]):
        return 8  # Transporte
    if any(k in text for k in ["suscripcion", "asesuisa", "seguro"]):
        return 3  # Pagos
    return 7  # Otros


def clean_emisor(name: str) -> str:
    """Limpia el nombre del emisor de DTE."""
    for suffix in ["S.A. DE C.V.", "S.A DE C.V.", "S.A. DE C. V.", "SOCIEDAD ANONIMA DE CAPITAL VARIABLE",
                   "S.A.", "LTDA. DE C.V."]:
        name = name.replace(f", {suffix}", "").replace(f" {suffix}", "")
    return name.strip().rstrip(",").strip()


def build_dte_description(dte: dict, max_items: int = 2) -> str:
    """Construye una descripción limpia para un DTE."""
    emisor = clean_emisor(dte.get("emisor_comercial", "N/A"))
    items = dte.get("items", [])
    if not items:
        return f"{emisor} — ${dte['total']:.2f}"
    parts = []
    for item in items[:max_items]:
        desc = item.get("descripcion", "")
        # Truncar descripciones largas a ~25 chars
        if len(desc) > 30:
            desc = desc[:27].rstrip() + "..."
        parts.append(f"{desc}")
    if len(items) > max_items:
        parts.append(f"+{len(items) - max_items} más")
    return f"{emisor} — {'; '.join(parts)}"[:200]


def clean_comercio(comercio: str) -> str:
    """Limpia el nombre del comercio de sufijos innecesarios."""
    for suffix in [" SANTA ANA SV", " SAN SALVADOR SV", " SANTA ANA SLV",
                   " SAN SALVADOR SLV", " LA LIBERTAD SV", " SANTA TECLA SV",
                   " PANAMA PA", " SHERMAN OAKS USA", " EL CONGO SANTA ANA"]:
        comercio = comercio.replace(suffix, "")
    return comercio.strip()


# ─── DB helpers ───────────────────────────────────────────────────────────────

def insert_transaction(conn, fecha, monto, clasificacion, descripcion, quien,
                       categoria_id, tipo_abono_id, occurrence: int = 1) -> bool:
    """Inserta una transacción. Devuelve True si se insertó, False si era duplicado.

    occurrence: N-ésima ocurrencia del mismo (fecha, monto, descripcion) en este run.
    N correos idénticos = N cargos legítimos (ej. 2 Uber de $1.72 el mismo día)."""
    monto_abs = round(abs(monto), 2)

    # 1. Dedup exacto occurrence-aware: fecha + monto + descripcion[:30]
    cnt = conn.execute(
        "SELECT COUNT(*) FROM transacciones WHERE fecha=? AND ABS(ABS(monto) - ?) < 0.01 "
        "AND LOWER(SUBSTR(descripcion,1,30)) = ?",
        (fecha, monto_abs, descripcion[:30].lower()),
    ).fetchone()[0]
    if cnt >= occurrence:
        return False

    # 2. Dedup semántico para pagos de tarjeta: "Pago a"/"Abono" + mismo tipo_abono_id + misma fecha + mismo monto
    desc_lower = descripcion.lower().strip()
    if desc_lower.startswith(("pago a ", "abono ")) and tipo_abono_id and tipo_abono_id > 1:
        existing2 = conn.execute(
            "SELECT 1 FROM transacciones WHERE fecha=? AND ABS(ABS(monto) - ?) < 0.01 "
            "AND tipo_abono_id = ? AND clasificacion = ? "
            "AND LOWER(SUBSTR(descripcion,1,4)) = ?",
            (fecha, monto_abs, tipo_abono_id, clasificacion, desc_lower[:4]),
        ).fetchone()
        if existing2:
            return False
    elif desc_lower.startswith("pago a ") and tipo_abono_id == 1:
        # Comparar hasta el separador '·' para distinguir bancos diferentes
        # (ej: "Pago a BAC · ..." vs "Pago a Cuscatlán · ...")
        sep_idx = descripcion.find("·")
        prefix_len = sep_idx if sep_idx > 0 else len(descripcion)
        desc_prefix = desc_lower[:prefix_len].strip()  # strip: "…Platinum · x" vs "…Platinum"
        existing2 = conn.execute(
            "SELECT 1 FROM transacciones WHERE fecha=? AND ABS(ABS(monto) - ?) < 0.01 "
            "AND tipo_abono_id = 1 AND clasificacion = 'Gasto' "
            "AND TRIM(LOWER(SUBSTR(descripcion,1,INSTR(descripcion||'·','·')-1))) = ?",
            (fecha, monto_abs, desc_prefix),
        ).fetchone()
        if existing2:
            return False

    conn.execute(
        """INSERT INTO transacciones (fecha, monto, clasificacion, descripcion, quien, categoria_id, tipo_abono_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (fecha, monto, clasificacion, descripcion, quien, categoria_id, tipo_abono_id),
    )
    return True


def google_tx_already_in_db(conn, fecha: str, monto_abs: float, tipo_abono_id: int,
                            descripcion: str, occurrence: int = 1) -> bool:
    """Evita duplicar un recibo de Google Play / Google Payments cuando el cargo ya
    entró antes vía alerta bancaria (ej. 'GOOGLE *Magic The Gath' en Promerica/Agrícola)
    o en un run previo.

    Compara fecha ±1 día, mismo monto, misma tarjeta (si se conoce) y pista Google/item.
    """
    monto_abs = round(abs(monto_abs), 2)
    desc_prefix = descripcion[:25].lower()
    if tipo_abono_id and tipo_abono_id > 1:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM transacciones "
            "WHERE fecha BETWEEN date(?, '-1 day') AND date(?, '+1 day') "
            "AND ABS(ABS(monto) - ?) < 0.01 "
            "AND tipo_abono_id = ? "
            "AND clasificacion IN ('Gasto', 'Gasto Recurrente') "
            "AND (LOWER(descripcion) LIKE '%google%' OR LOWER(descripcion) LIKE '%play%' "
            "     OR LOWER(SUBSTR(descripcion, 1, 25)) = ?)",
            (fecha, fecha, monto_abs, tipo_abono_id, desc_prefix),
        ).fetchone()[0]
    else:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM transacciones "
            "WHERE fecha BETWEEN date(?, '-1 day') AND date(?, '+1 day') "
            "AND ABS(ABS(monto) - ?) < 0.01 "
            "AND clasificacion IN ('Gasto', 'Gasto Recurrente') "
            "AND (LOWER(descripcion) LIKE '%google%' OR LOWER(SUBSTR(descripcion, 1, 25)) = ?)",
            (fecha, fecha, monto_abs, desc_prefix),
        ).fetchone()[0]
    return cnt >= occurrence


def fetch_recent_emails(cutoff, page_size: int = 100, max_pages: int = 80) -> dict:
    """Barre INBOX + carpetas de labels hasta llegar a correos más viejos que cutoff.

    Arquitectura: revisar TODOS los correos de la ventana y clasificar — NO buscar
    patrones conocidos (las búsquedas filtradas de himalaya envuelven la paginación
    y cualquier formato/remitente nuevo se pierde en silencio).

    Carpetas (2026-10-22): los filtros de Gmail archivan correos en labels fuera
    del INBOX, así que cada folder de SWEEP_FOLDERS se barre por separado y cada
    email guarda su folder de origen — read/download DEBEN pasarlo: los IDs IMAP
    son por carpeta y sin --folder se leería otro mensaje con el mismo ID.

    SIN dedupe entre carpetas a propósito: (from, subject, fecha-minuto) NO es
    identidad — hay mensajes genuinamente distintos con la misma clave (medido
    2026-10-22: 2x "Detalle de tu compra" en el mismo minuto = dos compras
    reales), y una clave repetida entre carpetas suele ser el mismo mensaje
    labeled sin archivar. Esos duplicados los absorben las capas de dedupe de la
    DB (insert_transaction); descartar en silencio aquí arriesga perder
    transacciones.
    """
    collected = {}
    for folder in SWEEP_FOLDERS:
        for e in _sweep_folder(folder, cutoff, page_size, max_pages):
            collected[(folder, e["id"])] = e
    return collected


def _sweep_folder(folder: str, cutoff, page_size: int = 100, max_pages: int = 80) -> list:
    """Barre una carpeta completa paginando hasta encontrar correos más viejos que cutoff."""
    found = []
    for page in range(1, max_pages + 1):
        cmd = (f"himalaya envelope list --folder {shlex.quote(folder)} "
               f"--page-size {page_size} --page {page}")
        emails = []
        for attempt in range(3):  # reintenta ante fallo/timeout transitorio de IMAP
            try:
                result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=90)
                emails = parse_envelope_list(result.stdout)
            except subprocess.TimeoutExpired:
                emails = []
            if emails:
                break
        if not emails:
            break
        page_dates = []
        for e in emails:
            try:
                dt = parse_himalaya_date(e["date"])
            except Exception:
                continue
            page_dates.append(dt)
            if dt.date() >= cutoff:
                found.append({**e, "parsed_date": dt, "folder": folder})
        if not page_dates:
            break
        # Break por MEDIANA de la página, no por el mínimo: un Date header roto
        # (spam con fecha epoch 1970) no debe truncar el barrido.
        page_dates.sort()
        mediana = page_dates[len(page_dates) // 2]
        if mediana.date() < cutoff:
            break
    return found


# ─── Main pipeline ────────────────────────────────────────────────────────────

def _match_planes(report: dict, days_back: int, dry_run: bool, enabled: bool = True):
    """Corre match_recurrentes.py como subproceso y anexa sus líneas al reporte.

    Vincula transacciones recién insertadas (o preexistentes sin ligar) con las
    cuotas pendientes de planes de pago recurrentes, marcándolas como ejecutadas.
    """
    if not enabled:
        return
    try:
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "match_recurrentes.py")
        cmd = [sys.executable, script, "--days", str(max(days_back, 2))]
        if dry_run:
            cmd.append("--dry-run")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        matched = 0
        for line in proc.stdout.splitlines():
            if line.startswith(("CUOTA-MATCH", "REVISAR-MATCH")):
                report["detalle"].append(line)
                if line.startswith("CUOTA-MATCH"):
                    matched += 1
        report["cuotas_matcheadas"] = matched
        if proc.returncode != 0:
            report["errores"].append(
                f"match_recurrentes falló (rc={proc.returncode}): {proc.stderr.strip()[:200]}")
    except Exception as ex:
        report["errores"].append(f"No se pudo correr match_recurrentes: {ex}")


def run(days_back: int = DAYS_BACK_DEFAULT, dry_run: bool = False,
        match_planes: bool = True) -> dict:
    """Ejecuta la sincronización completa. Devuelve un resumen."""
    cutoff = date.today() - timedelta(days=days_back)
    since_str = cutoff.strftime("%Y-%m-%d")

    report = {
        "fecha_ejecucion": datetime.now().isoformat(),
        "desde": since_str,
        "hasta": date.today().isoformat(),
        "compras_insertadas": 0,
        "abonos_insertados": 0,
        "duplicados_omitidos": 0,
        "cuotas_matcheadas": 0,
        "errores": [],
        "detalle": [],
    }

    # ── 1. Barrer TODOS los correos de la ventana (sin filtros de patrón) ──
    all_emails = fetch_recent_emails(cutoff)
    report["correos_revisados"] = len(all_emails)

    if not all_emails:
        report["errores"].append("No se encontraron correos en el rango de fechas.")
        _match_planes(report, days_back, dry_run, match_planes)
        return report

    # ── 2. Clasificar correos ──
    bank_purchase_emails = []
    factura_emails = []
    abono_emails = []
    service_emails = []   # (kind, email): pago_servicio / retiro / payway
    income_emails = []    # ingresos reales (PayPal)
    google_emails = []    # (kind, email): google_play / google_payments
    other_emails = []
    unrecognized = []  # red de seguridad: posibles transacciones en formato desconocido

    bank_keys = [normalize_sender(k) for k in BANK_SENDERS]
    factura_keys = [normalize_sender(k) for k in FACTURA_SENDERS]
    ignore_keys = [normalize_sender(k) for k in IGNORE_SENDERS]
    FACTURA_SUBJECT_KW = ["factura", "dte", "crédito fiscal", "comprobante",
                          "tributario", "documento electrónico"]

    for e in all_emails.values():
        subject_lower = e["subject"].lower()
        from_lower = e["from"].lower()
        from_norm = normalize_sender(e["from"])

        # Remitentes que nunca son transacciones
        if any(k in from_norm for k in ignore_keys):
            other_emails.append(e)
            continue

        # Filtrar promociones
        is_promo = any(kw in subject_lower for kw in PROMO_KEYWORDS)
        if is_promo:
            other_emails.append(e)
            continue

        # Abonos / Transfer365 / pagos de tarjeta
        if any(kw in subject_lower for kw in ["transfer365", "confirmación transacción spm",
                                               "notificacion banca movil", "banca movil",
                                               "banca móvil",
                                               "proceso de pago realizado"]):
            abono_emails.append(e)
            continue

        # Notificaciones de compra con tarjeta
        is_purchase = ("compra" in subject_lower and "tarjeta" in subject_lower) or \
                      ("compra con tdc" in subject_lower) or \
                      ("movimiento en su tarjeta" in subject_lower)  # Credisiman
        is_bank_notification = any(k in from_norm for k in bank_keys)
        # BAC no envía "notificación de compra" para POS: manda "Copia del cliente Voucher"
        is_bac_voucher = "voucher" in subject_lower and "credomatic" in from_norm

        # Otros formatos transaccionales conocidos
        is_pago_servicio = "pago de servicio" in subject_lower and "promericaotp" in from_norm
        is_retiro = "retiro sin tarjeta efectuado" in subject_lower and "promericaotp" in from_norm
        is_payway = "payway" in from_norm and ("transacción" in subject_lower or "transaccion" in subject_lower)
        is_paypal_income = "paypal" in from_norm and "ha recibido un pago" in subject_lower
        # Recibos de Google Play (apps, juegos, Google AI Pro / Google One) y Google Payments (GCP/APIs)
        is_google_play = "googleplay" in from_norm and (
            "order receipt" in subject_lower or "recibo de pedido" in subject_lower
        )
        is_google_play_refund = "googleplay" in from_norm and (
            "refund" in subject_lower and "approved" in subject_lower
        )
        is_google_payment = ("googlepayments" in from_norm or "paymentsnoreply" in from_norm) and (
            "payment" in subject_lower and "received" in subject_lower
        )
        # Abono a cuenta propia: puede ser movimiento entre cuentas propias → NO auto-insertar
        is_abono_recibido = "abono recibido" in subject_lower and "promericaotp" in from_norm

        if (is_purchase and is_bank_notification) or is_bac_voucher:
            bank_purchase_emails.append(e)
        elif is_pago_servicio:
            service_emails.append(("pago_servicio", e))
        elif is_retiro:
            service_emails.append(("retiro", e))
        elif is_payway:
            service_emails.append(("payway", e))
        elif is_paypal_income:
            income_emails.append(e)
        elif is_google_play:
            google_emails.append(("google_play", e))
        elif is_google_payment:
            google_emails.append(("google_payments", e))
        elif is_google_play_refund:
            report["detalle"].append(
                f"INFO GOOGLE-PLAY-REFUND id={e['id']} {e['parsed_date'].date()} | {e['subject'][:70]} (reembolso aprobado — verificar si el cargo original estaba registrado)"
            )
        elif is_abono_recibido:
            try:
                body = read_email(e["id"], e.get("folder", "INBOX"))
                m = re.search(r"Monto\s+\$\s*([\d.]+)\s+Realizada por\s+(.+?)\s+Cuenta", re.sub(r"\s+", " ", body))
                extra = f" ${m.group(1)} por {m.group(2).strip()}" if m else ""
            except Exception:
                extra = ""
            report["detalle"].append(
                f"INFO ABONO-RECIBIDO id={e['id']} {e['parsed_date'].date()}{extra} (no insertado: posible movimiento entre cuentas propias — verificar)"
            )
        elif any(kw in subject_lower for kw in FACTURA_SUBJECT_KW) or \
             (any(k in from_norm for k in factura_keys) and
              any(kw in subject_lower for kw in FACTURA_SUBJECT_KW)):
            # DTE: el pipeline filtra por receptor y omite utilities — el asunto basta
            factura_emails.append(e)
        else:
            # RED DE SEGURIDAD: nada se descarta en silencio. Si huele a transacción
            # (remitente bancario/conocido o asunto con pista de dinero) y no es ruido
            # de sistema (logins, OTPs, estados de cuenta), va a REVISAR.
            might_be_tx = any(k in from_norm for k in bank_keys + factura_keys) or \
                          any(h in subject_lower for h in TRANSACTION_HINTS)
            is_noise = any(kw in subject_lower for kw in IGNORE_SUBJECTS)
            if might_be_tx and not is_noise:
                unrecognized.append(e)
            else:
                other_emails.append(e)

    for e in unrecognized:
        report["detalle"].append(
            f"REVISAR id={e['id']} {e['parsed_date'].date()} | {e['from'][:45]} | {e['subject'][:70]}"
        )

    # ── 3. Procesar notificaciones bancarias de compra ──
    bank_txs = []
    for e in bank_purchase_emails:
        try:
            body = read_email(e["id"], e.get("folder", "INBOX"))
            info = parse_bank_notification(body, e["from"])
            if info.get("monto"):
                info["email_id"] = e["id"]
                info["email_fecha"] = e["parsed_date"].date().isoformat()
                bank_txs.append(info)
            else:
                report["detalle"].append(
                    f"REVISAR-PARSE id={e['id']} | {e['from'][:45]} | {e['subject'][:60]} (formato de compra no reconocido)"
                )
        except Exception as ex:
            report["errores"].append(f"Error leyendo bank email {e['id']}: {ex}")

    # ── 3b. Procesar pagos de servicio / retiros (gastos) y PayWay (solo denegadas) ──
    SERVICE_PARSERS = {"pago_servicio": parse_pago_servicio_promerica,
                       "retiro": parse_retiro_promerica,
                       "payway": parse_payway}
    for kind, e in service_emails:
        try:
            body = read_email(e["id"], e.get("folder", "INBOX"))
            info = SERVICE_PARSERS[kind](body)
            if kind == "payway":
                # PayWay exitoso duplica la notificación de compra Cuscatlán (fuente de
                # verdad). Solo se reportan las DENEGADAS, que el banco no notifica.
                if info.get("denegada"):
                    report["detalle"].append(
                        f"⚠️ PAGO DENEGADO {e['parsed_date'].date()} {info.get('comercio','?')[:40]} — cargo automático PayWay rechazado (id={e['id']})"
                    )
            elif info.get("monto"):
                info["email_id"] = e["id"]
                info["email_fecha"] = e["parsed_date"].date().isoformat()
                bank_txs.append(info)
            else:
                report["detalle"].append(
                    f"REVISAR-PARSE id={e['id']} | {e['from'][:45]} | {e['subject'][:60]} ({kind} sin monto parseable)"
                )
        except Exception as ex:
            report["errores"].append(f"Error leyendo {kind} email {e['id']}: {ex}")

    # ── 3c. Procesar ingresos (PayPal) ──
    income_txs = []
    for e in income_emails:
        try:
            body = read_email(e["id"], e.get("folder", "INBOX"))
            info = parse_paypal_income(body)
            if info.get("monto"):
                info["email_id"] = e["id"]
                info["email_fecha"] = e["parsed_date"].date().isoformat()
                income_txs.append(info)
            else:
                report["detalle"].append(
                    f"REVISAR-PARSE id={e['id']} | {e['from'][:45]} | {e['subject'][:60]} (ingreso sin monto parseable)"
                )
        except Exception as ex:
            report["errores"].append(f"Error leyendo income email {e['id']}: {ex}")

    # ── 3d. Procesar recibos Google Play / Google Payments (GCP & APIs) ──
    GOOGLE_PARSERS = {
        "google_play": parse_google_play,
        "google_payments": parse_google_payments,
    }
    google_txs = []
    for kind, e in google_emails:
        try:
            body = read_email(e["id"], e.get("folder", "INBOX"))
            info = GOOGLE_PARSERS[kind](body)
            if info.get("es_gratis"):
                continue  # trials / actualizaciones $0.00
            if info.get("monto"):
                info["email_id"] = e["id"]
                info["email_fecha"] = e["parsed_date"].date().isoformat()
                google_txs.append(info)
            else:
                report["detalle"].append(
                    f"REVISAR-PARSE id={e['id']} | {e['from'][:45]} | {e['subject'][:60]} ({kind} sin monto parseable)"
                )
        except Exception as ex:
            report["errores"].append(f"Error leyendo {kind} email {e['id']}: {ex}")

    # ── 4. Procesar facturas DTE ──
    dtes = []
    for e in factura_emails:
        try:
            target_dir = f"/tmp/dte_{e['id']}"
            files = download_attachments(e["id"], target_dir, e.get("folder", "INBOX"))
            json_file = next((f for f in files if f.endswith(".json")), None)
            if json_file:
                dte = parse_dte_json(json_file)
                # Filter: only process DTEs where receptor is Josue
                receptor_name = (dte.get("receptor", "") or "").lower()
                if "josue" not in receptor_name and "escalante" not in receptor_name:
                    # Skip DTEs not addressed to the user (e.g. veterinary receipts)
                    continue
                # Skip utility bills (Claro, AES, etc.) — son facturas por pagar, no gastos realizados
                emisor_name = (dte.get("emisor_nombre", "") or dte.get("emisor_comercial", "") or "").lower()
                if any(kw in emisor_name for kw in SKIP_DTE_EMISORS):
                    report["detalle"].append(f"OMITIDO DTE {dte['fecha']} ${dte['total']:.2f} {dte['emisor_comercial'][:40]} (factura por pagar)")
                    continue
                dte["email_id"] = e["id"]
                dtes.append(dte)
        except Exception as ex:
            report["errores"].append(f"Error procesando DTE {e['id']}: {ex}")

    # ── 5. Procesar abonos/Transfer365 ──
    abonos = []
    for e in abono_emails:
        try:
            body = read_email(e["id"], e.get("folder", "INBOX"))
            info = parse_transfer365(body)
            if info.get("tipo") == "incoming_transfer" and info.get("monto"):
                income_txs.append({"banco": "transfer365",
                                   "monto": info["monto"],
                                   "comercio": info.get("descripcion", "Transfer365 recibido"),
                                   "fecha_hora": info.get("fecha_hora", ""),
                                   "email_id": e["id"],
                                   "email_fecha": e["parsed_date"].date().isoformat()})
            elif info.get("tipo") == "self_transfer" and info.get("monto"):
                report["detalle"].append(
                    f"INFO SELF-TRANSFER {e['parsed_date'].date()} ${info['monto']:.2f} "
                    f"*{info.get('cuenta_origen','?')}→*{info.get('cuenta_destino','?')} (movimiento entre cuentas propias — no insertado)"
                )
            elif info.get("monto") and info.get("tarjeta_destino"):
                info["email_id"] = e["id"]
                abonos.append(info)
            elif info.get("monto") and info.get("tipo") in ("transfer", "transfer365"):
                # Transferencia saliente a cuenta (ej. pago préstamo BAC) — gasto simple
                info["email_id"] = e["id"]
                abonos.append(info)
            else:
                report["detalle"].append(
                    f"REVISAR-PARSE id={e['id']} | {e['from'][:45]} | {e['subject'][:60]} (abono/transfer sin monto — posible QR o formato nuevo)"
                )
        except Exception as ex:
            report["errores"].append(f"Error leyendo abono {e['id']}: {ex}")

    # ── 5b. Deduplicar abonos: Transfer365 y Banca Móvil reportan el mismo pago ──
    seen_payments = {}
    unique_abonos = []
    for ab in abonos:
        tarjeta = ab.get("tarjeta_destino", "")
        monto = round(ab.get("monto", 0), 2)
        fecha_raw = ab.get("fecha_hora", "")
        fecha_norm = parse_abono_fecha(fecha_raw)
        if not fecha_norm:
            report["errores"].append(f"No se pudo parsear fecha de abono: {fecha_raw!r}")
            continue

        dedup_key = (fecha_norm, monto, tarjeta)
        if dedup_key in seen_payments:
            report["duplicados_omitidos"] += 1
            continue
        seen_payments[dedup_key] = len(unique_abonos)
        unique_abonos.append(ab)

    abonos = unique_abonos

    # ── 6. Cruzar facturas con notificaciones bancarias ──
    conn = sqlite3.connect(DB_PATH)
    load_tech_categories(conn)
    used_dtes = set()
    used_google = set()

    try:
        if dry_run:
            report["bank_txs"] = len(bank_txs)
            report["google_txs"] = len(google_txs)
            report["dtes"] = len(dtes)
            report["abonos"] = len(abonos)
            for btx in bank_txs:
                bdate = parse_bank_date(btx.get("fecha_hora", "")) or btx.get("email_fecha", "?")
                comercio = clean_comercio(btx.get("comercio", ""))
                report["detalle"].append(
                    f"COMPRA {bdate} ${btx['monto']:.2f} {btx['banco']} *{btx.get('tarjeta','?')} → {comercio[:50]}"
                )
            for gtx in google_txs:
                gdate = parse_bank_date(gtx.get("fecha_hora", "")) or gtx.get("email_fecha", "?")
                tag = "GOOGLE-PLAY" if gtx.get("source") == "google_play" else "GOOGLE-PAY"
                report["detalle"].append(
                    f"{tag} {gdate} ${gtx['monto']:.2f} *{gtx.get('tarjeta','?')} → {gtx.get('comercio','?')[:55]}"
                )
            for itx in income_txs:
                report["detalle"].append(
                    f"INGRESO {itx.get('email_fecha','?')} ${itx['monto']:.2f} {itx.get('comercio','?')[:50]}"
                )
            for dte in dtes:
                report["detalle"].append(
                    f"DTE {dte['fecha']} ${dte['total']:.2f} {dte['emisor_comercial'][:30]} cod={dte['pago_codigo']}"
                )
            for ab in abonos:
                report["detalle"].append(
                    f"ABONO ${ab['monto']:.2f} → *{ab.get('tarjeta_destino','?')} {ab.get('banco_destino','')[:30]}"
                )
            return report

        # ── 7. Insertar compras (matched + bank-only + google-only + DTE-only) ──
        occ_counter = {}
        for btx in bank_txs:
            bdate = parse_bank_date(btx.get("fecha_hora", "")) or btx.get("email_fecha")
            if not bdate:
                report["errores"].append(f"Sin fecha para compra de {btx.get('banco')}: {btx.get('comercio','?')[:40]}")
                continue
            bmonto = round(btx["monto"], 2)

            # Buscar DTE match
            best_match = None
            for dte in dtes:
                if dte["email_id"] in used_dtes:
                    continue
                dmonto = round(dte["total"], 2)
                if abs(bmonto - dmonto) <= 0.10:
                    try:
                        d_dt = datetime.strptime(dte["fecha"], "%Y-%m-%d")
                        b_dt = datetime.strptime(bdate, "%Y-%m-%d")
                        if abs((d_dt - b_dt).days) <= 1:
                            best_match = dte
                            used_dtes.add(dte["email_id"])
                            break
                    except Exception:
                        pass

            # Buscar match con recibo Google Play / Google Payments (evita duplicados y enriquece desc)
            google_match = None
            bcomercio_lower = (btx.get("comercio") or "").lower()
            for gtx in google_txs:
                if gtx["email_id"] in used_google:
                    continue
                gmonto = round(gtx["monto"], 2)
                if abs(bmonto - gmonto) <= 0.10:
                    gdate = parse_bank_date(gtx.get("fecha_hora", "")) or gtx.get("email_fecha")
                    if not gdate:
                        continue
                    try:
                        g_dt = datetime.strptime(gdate, "%Y-%m-%d")
                        b_dt = datetime.strptime(bdate, "%Y-%m-%d")
                        same_card = btx.get("tarjeta") and gtx.get("tarjeta") and btx["tarjeta"] == gtx["tarjeta"]
                        is_google_bank = "google" in bcomercio_lower
                        if abs((g_dt - b_dt).days) <= 1 and (same_card or is_google_bank):
                            google_match = gtx
                            used_google.add(gtx["email_id"])
                            break
                    except Exception:
                        pass

            card_info = CARD_MAP.get(btx.get("tarjeta", ""), {"tipo_abono_id": 1, "banco": "Efectivo"})

            if best_match:
                desc = build_dte_description(best_match)
                cat = categorize(btx.get("comercio", ""), desc)
            elif google_match:
                desc = google_match.get("comercio", clean_comercio(btx.get("comercio", "N/A")))[:200]
                cat = categorize(desc, btx.get("comercio", ""))
            else:
                desc = clean_comercio(btx.get("comercio", "N/A"))[:200]
                cat = categorize(btx.get("comercio", ""))

            occ_key = (bdate, bmonto, desc[:30].lower())
            occ_counter[occ_key] = occ_counter.get(occ_key, 0) + 1
            inserted = insert_transaction(conn, bdate, -bmonto, "Gasto", desc,
                                          "Josue", cat, card_info["tipo_abono_id"],
                                          occurrence=occ_counter[occ_key])
            if inserted:
                report["compras_insertadas"] += 1
                report["detalle"].append(f"COMPRA {bdate} ${bmonto:.2f} {desc[:50]}")
            else:
                report["duplicados_omitidos"] += 1

        # Recibos de Google Play / Google Payments sin alerta bancaria en este run
        google_occ = {}
        for gtx in google_txs:
            if gtx["email_id"] in used_google:
                continue
            gdate = parse_bank_date(gtx.get("fecha_hora", "")) or gtx.get("email_fecha")
            if not gdate:
                report["errores"].append(f"Sin fecha para recibo Google: {gtx.get('comercio','?')[:40]}")
                continue
            gmonto = round(gtx["monto"], 2)
            card_info = CARD_MAP.get(gtx.get("tarjeta", ""), {"tipo_abono_id": 1, "banco": "Efectivo"})
            tipo_abono_id = int(card_info["tipo_abono_id"])
            desc = (gtx.get("comercio") or "Google Play")[:200]
            cat = categorize(desc)

            gkey = (gdate, gmonto, tipo_abono_id)
            google_occ[gkey] = google_occ.get(gkey, 0) + 1
            if google_tx_already_in_db(conn, gdate, gmonto, tipo_abono_id, desc,
                                       occurrence=google_occ[gkey]):
                report["duplicados_omitidos"] += 1
                continue

            inserted = insert_transaction(conn, gdate, -gmonto, "Gasto", desc,
                                          "Josue", cat, tipo_abono_id,
                                          occurrence=google_occ[gkey])
            if inserted:
                report["compras_insertadas"] += 1
                tag = "GOOGLE-PLAY" if gtx.get("source") == "google_play" else "GOOGLE-PAY"
                report["detalle"].append(f"{tag} {gdate} ${gmonto:.2f} {desc[:50]}")
            else:
                report["duplicados_omitidos"] += 1

        # Ingresos (PayPal) — positivos, Efectivo, categoría Otros
        for itx in income_txs:
            fecha = parse_bank_date(itx.get("fecha_hora", "")) or itx.get("email_fecha")
            if not fecha:
                continue
            desc = clean_comercio(itx.get("comercio", "PayPal"))[:200]
            inserted = insert_transaction(conn, fecha, round(itx["monto"], 2), "Ingreso",
                                          desc, "Josue", 7, 1)
            if inserted:
                report["abonos_insertados"] += 1
                report["detalle"].append(f"INGRESO {fecha} ${itx['monto']:.2f} {desc[:50]}")
            else:
                report["duplicados_omitidos"] += 1

        # DTEs sin match bancario (efectivo)
        for dte in dtes:
            if dte["email_id"] in used_dtes:
                continue
            desc = build_dte_description(dte)
            cat = categorize(dte.get("emisor_comercial", ""), desc)
            tipo_abono = 1  # Efectivo por defecto si no hay match bancario

            inserted = insert_transaction(conn, dte["fecha"], -(dte["total"] or 0), "Gasto", desc,
                                          "Josue", cat, tipo_abono)
            if inserted:
                report["compras_insertadas"] += 1
                report["detalle"].append(f"DTE {dte['fecha']} ${dte['total']:.2f} {desc[:50]}")
            else:
                report["duplicados_omitidos"] += 1

        # ── 8. Insertar abonos (doble entrada para pagos a tarjeta, simple para transferencias) ──
        for ab in abonos:
            monto = ab["monto"]
            tarjeta = ab.get("tarjeta_destino", "")
            card_info = CARD_MAP.get(tarjeta, None)

            # Parsear fecha
            fecha = parse_abono_fecha(ab.get("fecha_hora", ""))
            if not fecha:
                report["errores"].append(f"No se pudo parsear fecha de abono: {ab.get('fecha_hora','')!r}")
                continue

            abono_tipo = ab.get("tipo", "transfer")

            if abono_tipo == "card_payment" and card_info:
                # Doble entrada: débito efectivo + abono a tarjeta
                # Determinar tipo_desc: Transfer365 si tiene tipo_producto o banco_destino, sino Banca Móvil
                if ab.get("tipo_producto") or ab.get("banco_destino"):
                    tipo_desc = "Transfer365"
                else:
                    tipo_desc = "Banca Móvil"

                desc_pago = f"Pago a {card_info['banco']} · {tipo_desc} {fecha[5:]}"[:200]
                desc_abono = f"Abono {card_info['banco']} · {tipo_desc} {fecha[5:]}"[:200]

                ins1 = insert_transaction(conn, fecha, -monto, "Gasto", desc_pago,
                                          "Josue", 3, 1)  # Efectivo
                ins2 = insert_transaction(conn, fecha, monto, "Ingreso", desc_abono,
                                          "Josue", 3, card_info["tipo_abono_id"])

                if ins1 and ins2:
                    report["abonos_insertados"] += 2
                    report["detalle"].append(f"ABONO {fecha} ${monto:.2f} → {card_info['banco']} *{tarjeta}")
                elif ins1 or ins2:
                    report["abonos_insertados"] += 1
                    report["duplicados_omitidos"] += 1
                else:
                    report["duplicados_omitidos"] += 2
            else:
                # Transferencia a terceros (no es pago de tarjeta) — gasto simple
                desc_transfer = ab.get("descripcion", "Transfer365")
                banco_dest = ab.get("banco_destino", "")
                desc = f"Transfer365 · {desc_transfer}"[:200]
                cat = categorize(desc_transfer)

                ins = insert_transaction(conn, fecha, -monto, "Gasto", desc,
                                         "Josue", cat, 1)  # Efectivo
                if ins:
                    report["compras_insertadas"] += 1
                    report["detalle"].append(f"TRANSFER {fecha} ${monto:.2f} → {desc_transfer[:40]} ({banco_dest[:25]})")
                else:
                    report["duplicados_omitidos"] += 1

        conn.commit()
    finally:
        conn.close()

    # ── 9. Vincular transacciones con cuotas de planes recurrentes ──
    _match_planes(report, days_back, dry_run, match_planes)

    return report


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Sincroniza correos de bancos y facturas a la DB de finanzas")
    parser.add_argument("--days", type=int, default=DAYS_BACK_DEFAULT,
                        help=f"Días hacia atrás a procesar (default: {DAYS_BACK_DEFAULT})")
    parser.add_argument("--dry-run", action="store_true",
                        help="Solo reportar, no insertar en DB")
    parser.add_argument("--no-match", action="store_true",
                        help="No correr el matcher de cuotas recurrentes al final")
    args = parser.parse_args()

    print(f"🔄 Sincronizando correos → DB (últimos {args.days} días)...")
    if args.dry_run:
        print("⚠️  DRY RUN — no se insertará nada en la DB")

    report = run(days_back=args.days, dry_run=args.dry_run,
                 match_planes=not args.no_match)

    print(f"\n{'═' * 60}")
    print(f"📊 REPORTE DE SINCRONIZACIÓN")
    print(f"{'═' * 60}")
    print(f"  Período: {report['desde']} → {report['hasta']}")
    print(f"  Correos revisados: {report.get('correos_revisados', '?')}")
    print(f"  Compras insertadas: {report['compras_insertadas']}")
    print(f"  Abonos insertados:  {report['abonos_insertados']}")
    print(f"  Duplicados omitidos: {report['duplicados_omitidos']}")
    if report.get("cuotas_matcheadas"):
        print(f"  🔁 Cuotas recurrentes ejecutadas: {report['cuotas_matcheadas']}")
    n_revisar = len([d for d in report.get("detalle", []) if d.startswith("REVISAR")])
    if n_revisar:
        print(f"  ⚠️  POR REVISAR: {n_revisar} correo(s) con posible transacción en formato desconocido")

    if report.get("errores"):
        print(f"\n⚠️  Errores ({len(report['errores'])}):")
        for err in report["errores"][:10]:
            print(f"  • {err}")

    if report.get("detalle"):
        print(f"\n📝 Detalle:")
        for line in report["detalle"]:
            print(f"  • {line}")

    total_inserted = report["compras_insertadas"] + report["abonos_insertados"]
    print(f"\n✅ Total insertado: {total_inserted} transacciones")

    if total_inserted == 0 and not report["errores"]:
        print("ℹ️  No había nada nuevo que sincronizar.")

    return 0 if not report["errores"] else 1


if __name__ == "__main__":
    sys.exit(main())
