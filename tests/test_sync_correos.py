"""Safety-net tests for every email parser and helper in sync_correos.py.

Imports functions directly — never executes sync_correos.py against any real DB or himalaya.
"""

import json
import sqlite3

import pytest

import sync_correos as sc

# ── Utility & date parsers ────────────────────────────────────────────────────

def test_normalize_sender_and_strip_html():
    assert sc.normalize_sender("Notificaciones Banco Cuscatlán <info@bancocuscatlan.com>") == (
        "notificacionesbancocuscatlaninfobancocuscatlancom"
    )
    assert sc.strip_html("<html><body><p>Hola   <b>Mundo</b></p><div>$12.50</div></body></html>") == (
        "Hola Mundo $12.50"
    )


def test_parse_envelope_list_with_pipes_in_subject():
    sample = """
| ID | FLAGS | SUBJECT | FROM | DATE |
|---|---|---|---|---|
| 101 | Seen | Notificación de compra | Promo | Banco Agrícola | 2026-11-05 14:22-06:00 |
| 102 |  | Copia del cliente Voucher | BAC Credomatic | 2026-11-06 09:10-06:00 |
"""
    rows = sc.parse_envelope_list(sample)
    assert len(rows) == 2
    assert rows[0] == {
        "id": 101,
        "flags": "Seen",
        "subject": "Notificación de compra | Promo",
        "from": "Banco Agrícola",
        "date": "2026-11-05 14:22-06:00",
    }
    assert rows[1]["id"] == 102
    assert rows[1]["flags"] == ""
    assert rows[1]["subject"] == "Copia del cliente Voucher"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("05/11/2026 14:30:12", "2026-11-05"),
        ("05/11/2026 a las 14:30:12", "2026-11-05"),
        ("05/11/2026 14:30", "2026-11-05"),
        ("2026-11-05 14:30", "2026-11-05"),
        ("05/11/2026", "2026-11-05"),
        ("2026-11-05", "2026-11-05"),
        ("invalid", None),
    ],
)
def test_parse_bank_date(raw, expected):
    assert sc.parse_bank_date(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("05/11/2026 02:15:30 PM", "2026-11-05"),
        ("05/11/2026 14:15:30", "2026-11-05"),
        ("2026-11-05 14:15:30", "2026-11-05"),
        ("9 de noviembre de 2026 a las 10:15:00 a. m.", "2026-11-09"),
        ("25 de diciembre de 2026", "2026-12-25"),
        ("not-a-date", None),
    ],
)
def test_parse_abono_fecha(raw, expected):
    assert sc.parse_abono_fecha(raw) == expected


def test_parse_en_date_and_resolve_payment_method():
    assert sc.parse_en_date("Dec 9, 2026") == "2026-12-09"
    assert sc.parse_en_date("December 9, 2026") == "2026-12-09"
    assert sc.parse_en_date("bad") is None

    assert sc.resolve_payment_method("Mastercard-8831") == "8831"
    assert sc.resolve_payment_method("Visa •••• 5768") == "5768"
    assert sc.resolve_payment_method("•••• 1721") == "1721"
    assert sc.resolve_payment_method("Cusca Black") == "8831"
    assert sc.resolve_payment_method("Tarjeta Promerica Platinum Personal") == "1635"
    assert sc.resolve_payment_method("Unknown Wallet") == ""


# ── Bank purchase notifications (all 6 formats) ───────────────────────────────

def test_parse_bank_notification_agricola():
    body = (
        "Estimado cliente, se ha realizado una compra por USD 42.75 "
        "con su tarjeta de crédito 1721 en SUPER SELECTOS SANTA ANA SV. "
        "Fecha/Hora: 05/11/2026 18:45:10"
    )
    info = sc.parse_bank_notification(body, "Notificaciones Banco Agrícola <notificaciones@bancoagricola.com>")
    assert info == {
        "banco": "agricola",
        "monto": 42.75,
        "tarjeta": "1721",
        "comercio": "SUPER SELECTOS SANTA ANA SV",
        "fecha_hora": "05/11/2026 18:45:10",
    }


def test_parse_bank_notification_cuscatlan_with_mojibake():
    body = (
        "Se autorizó compra por USD 18.50 con su tarjeta XXXXXXXXXX8831 "
        "en STARBUCKS MULTIPLAZA el d\ufffda 2026-11-08 09:30 gracias."
    )
    info = sc.parse_bank_notification(body, "Notificaciones Banco Cuscatlán")
    assert info == {
        "banco": "cuscatlan",
        "monto": 18.50,
        "tarjeta": "8831",
        "comercio": "STARBUCKS MULTIPLAZA",
        "fecha_hora": "2026-11-08 09:30",
    }


def test_parse_bank_notification_promerica():
    body = (
        "Detalle de compra Monto: $ 63.20 Comercio: PRICESMART SANTA ELENA "
        "Número de Tarjeta: XXXX-XXXX-XXXX-1635 Fecha y hora: 10/11/2026 15:12:00 "
        "País de origen: EL SALVADOR"
    )
    info = sc.parse_bank_notification(body, "promericaotp@promerica.com.sv")
    assert info == {
        "banco": "promerica",
        "monto": 63.20,
        "comercio": "PRICESMART SANTA ELENA",
        "tarjeta": "1635",
        "fecha_hora": "10/11/2026 15:12:00",
    }


def test_parse_bank_notification_bac_standard_and_voucher():
    body_std = (
        "Notificación BAC Credomatic Tarjeta Visa 5768 "
        "12/11/2026 11:20 Dólar 20.00 OPENAI *CHATGPT SUBSCR Aprobado"
    )
    assert sc.parse_bank_notification(body_std, "alertas@baccredomatic.com") == {
        "banco": "bac",
        "tarjeta": "5768",
        "fecha_hora": "12/11/2026 11:20",
        "monto": 20.00,
        "comercio": "OPENAI *CHATGPT SUBSCR",
    }

    body_voucher = (
        "Voucher del Cliente adjunto. LA PAMPA ARGENTINA VISA ****8927 "
        "NOV 14, 26 - 19:45 VENTA US$ 54.90 Total: US$ 54.90"
    )
    assert sc.parse_bank_notification(body_voucher, "BAC Credomatic") == {
        "banco": "bac",
        "monto": 54.90,
        "tarjeta": "8927",
        "comercio": "LA PAMPA ARGENTINA",
        "fecha_hora": "2026-11-14 19:45",
    }


def test_parse_bank_notification_credisiman():
    body = (
        "Movimiento en su tarjeta *CREDISIMAN CTES. DIAMANTE 5641* "
        "por USD * $ 35.00 en *ALMACENES SIMAN* fecha 15/11/2026."
    )
    assert sc.parse_bank_notification(body, "Notificaciones Credisiman") == {
        "banco": "credisiman",
        "tarjeta": "5641",
        "monto": 35.00,
        "comercio": "ALMACENES SIMAN",
        "fecha_hora": "15/11/2026",
    }


# ── Service, PayWay, PayPal, Google Play/Payments, DTE parsers ────────────────

def test_parse_pago_servicio_and_retiro_promerica():
    body_srv = (
        "Se realizó el pago satisfactoriamente de AES CLESA ENERGIA, asociada a su cuenta "
        "por un monto de $61.45 el jueves 12 de noviembre de 2026."
    )
    assert sc.parse_pago_servicio_promerica(body_srv) == {
        "banco": "promerica",
        "comercio": "AES CLESA ENERGIA",
        "monto": 61.45,
        "fecha_hora": "2026-11-12",
    }

    body_ret = "Monto generado $100.00 Fecha retiro token 15/11/2026 03:25:10 P"
    assert sc.parse_retiro_promerica(body_ret) == {
        "banco": "promerica",
        "comercio": "Retiro sin tarjeta",
        "monto": 100.00,
        "fecha_hora": "2026-11-15 15:25",
    }


def test_parse_payway_approved_and_denied():
    body_ok = (
        "Notificación de Transacción APROBADA Monto Pagado: $ 45.99 "
        "Terminación de TarjetaX-7920 Nombre del Colector CLARO HOGAR "
        "Número de Teléfono 22223333 Fecha de Solicitud: 10/11/2026 08:15:00"
    )
    assert sc.parse_payway(body_ok) == {
        "banco": "payway",
        "monto": 45.99,
        "tarjeta": "7920",
        "comercio": "CLARO HOGAR",
        "fecha_hora": "10/11/2026 08:15:00",
    }

    body_den = "Transacción DENEGADA en servicio de Claro Nombre del Colector CLARO SV Número de Teléfono 0"
    assert sc.parse_payway(body_den) == {
        "banco": "payway",
        "denegada": True,
        "comercio": "Claro",
    }


def test_parse_paypal_income():
    body = "Hola,\nAcme Consulting LLC le ha enviado dinero. Usted recibió $250.00 USD hoy."
    assert sc.parse_paypal_income(body) == {
        "banco": "paypal",
        "monto": 250.00,
        "comercio": "PayPal · Acme Consulting LLC",
    }


def test_parse_google_play_and_google_payments():
    gp_body = (
        "Order number: GPA.1234-5678 Order date: Nov 9, 2026 "
        "Item Price Google AI Pro (2 TB) (by Google LLC) $19.99 Total: $19.99 "
        "Payment method: Mastercard-8831 Questions? Visit help."
    )
    assert sc.parse_google_play(gp_body) == {
        "banco": "google_play",
        "source": "google_play",
        "monto": 19.99,
        "fecha_hora": "2026-11-09",
        "order_id": "GPA.1234-5678",
        "item": "Google AI Pro (2 TB)",
        "comercio": "Google Play — Google AI Pro (2 TB)",
        "payment_method_raw": "Mastercard-8831",
        "tarjeta": "8831",
    }

    assert sc.parse_google_play("Total: $0.00")["es_gratis"] is True

    gpay_body = (
        "Your payment of $14.32 on Visa •••• 5768 was applied to "
        "Google Cloud Platform & APIs on Nov 12, 2026."
    )
    assert sc.parse_google_payments(gpay_body) == {
        "banco": "google_payments",
        "source": "google_payments",
        "monto": 14.32,
        "tarjeta": "5768",
        "comercio": "Google Cloud Platform & APIs",
        "fecha_hora": "2026-11-12",
    }
    assert sc.parse_google_payments("Your payment of $0.00")["es_gratis"] is True


def test_parse_dte_json_utf8_and_wrapped(tmp_path):
    payload = {
        "dteJson": json.dumps(
            {
                "identificacion": {"fecEmi": "2026-11-05", "horEmi": "12:00:00", "codigoGeneracion": "ABC-123", "tipoMoneda": "USD"},
                "emisor": {"nombre": "FARMAVALUE, S.A. DE C.V.", "nombreComercial": "FARMAVALUE", "nit": "0614-123456"},
                "receptor": {"nombre": "JOSUE ESCALANTE"},
                "cuerpoDocumento": [
                    {"descripcion": "Vitamina C 1000mg caja 30 tabletas", "cantidad": 1, "precioUni": 12.50, "ivaItem": 1.63}
                ],
                "resumen": {
                    "totalPagar": 14.13,
                    "totalIva": 1.63,
                    "subTotal": 12.50,
                    "condicionOperacion": 1,
                    "pagos": [{"codigo": "03", "montoPago": 14.13}],
                },
            }
        )
    }
    f = tmp_path / "factura.json"
    f.write_text(json.dumps(payload), encoding="utf-8-sig")
    parsed = sc.parse_dte_json(str(f))
    assert parsed["fecha"] == "2026-11-05"
    assert parsed["total"] == 14.13
    assert parsed["emisor_comercial"] == "FARMAVALUE"
    assert parsed["pago_codigo"] == "03"
    assert sc.build_dte_description(parsed) == "FARMAVALUE — Vitamina C 1000mg caja 30 t..."


# ── Transfer365 & Banca Móvil parser (all variants) ───────────────────────────

def test_parse_transfer365_variants():
    # 1. Transfer365 card payment
    b1 = (
        "Notificación Transfer365 Tipo de producto: Pago de tarjeta de crédito "
        "Producto destino: ****5768 Destino: BAC Credomatic Descripción: Pago tarjeta "
        "Cuenta del debito: ****7475 Monto de la transacción: $ 450.00 "
        "Fecha y hora: 25/11/2026 09:30:00 AM"
    )
    r1 = sc.parse_transfer365(b1)
    assert r1["tipo"] == "card_payment"
    assert r1["monto"] == 450.0
    assert r1["tarjeta_destino"] == "5768"
    assert r1["banco_destino"] == "BAC Credomatic"

    # 2. Transfer365 regular transfer
    b2 = (
        "Transfer365 Tipo de producto: Cuenta de ahorro Producto destino: ****9999 "
        "Destino: Banco Agrícola Descripción: Alquiler noviembre Cuenta del debito: ****7475 "
        "Monto de la transacción: $ 650.00 Fecha y hora: 05/11/2026 10:00:00 AM"
    )
    r2 = sc.parse_transfer365(b2)
    assert r2["tipo"] == "transfer"
    assert r2["monto"] == 650.0
    assert r2["descripcion"] == "Alquiler noviembre"

    # 3. Banca Móvil card payment
    b3 = (
        "Notificación Banca Movil pago de tarjeta ****1635 desde cuenta No. ****7475 "
        "por un monto de $ 120.50 el 10 de noviembre de 2026 a las 11:05:00 a. m."
    )
    r3 = sc.parse_transfer365(b3)
    assert r3["tipo"] == "card_payment"
    assert r3["monto"] == 120.50
    assert r3["tarjeta_destino"] == "1635"

    # 4. Cuscatlán receiver
    b4 = "Abono recibido a TARJETA DE CREDITO XXXXXX8831 Monto: USD 310.00 Fecha y hora: 20/11/2026 02:10:5 P"
    r4 = sc.parse_transfer365(b4)
    assert r4 == {
        "tarjeta_destino": "8831",
        "tipo": "card_payment",
        "monto": 310.0,
        "fecha_hora": "20/11/2026 14:10:05",
    }

    # 5. BAC card receiver
    b5 = "Se aplicó abono a su tarjeta: ****5768 Monto: $ 200.00 Fecha de aplicación: 2026-11-21 16:00:00"
    r5 = sc.parse_transfer365(b5)
    assert r5["tipo"] == "card_payment" and r5["tarjeta_destino"] == "5768" and r5["monto"] == 200.0

    # 6. Agrícola card receiver (defaults to 1721)
    b6 = "Abono por Pago de Tarjeta Monto: 185.25 Fecha y hora: 20261122 091530"
    r6 = sc.parse_transfer365(b6)
    assert r6 == {
        "tarjeta_destino": "1721",
        "tipo": "card_payment",
        "monto": 185.25,
        "fecha_hora": "2026-11-22 09:15:30",
    }

    # 7. BAC account receiver
    b7 = "Se aplicó abono a su cuenta: ****1122 Monto: $ 300.00 Concepto: Cuota préstamo Banco Origen Promerica Fecha de aplicación: 2026-11-23 08:00:00"
    r7 = sc.parse_transfer365(b7)
    assert r7["tipo"] == "transfer" and r7["monto"] == 300.0 and r7["descripcion"] == "Cuota préstamo"

    # 8. Promerica incoming transfer
    b8 = "Transfer365 del Banco Central de Reserva recibida $ 500.00 MARIA LOPEZ Transferencia de Fondos 24/11/2026 01:30:00 PM"
    r8 = sc.parse_transfer365(b8)
    assert r8["tipo"] == "incoming_transfer" and r8["monto"] == 500.0 and r8["descripcion"] == "Transfer365 · MARIA LOPEZ"
    assert r8["fecha_hora"] == "24/11/2026 13:30:00"

    # 9. Promerica own card payment
    b9 = "Pago de tarjeta de crédito 4532****1635 por un monto de $ 99.00 el 15 de noviembre de 2026"
    r9 = sc.parse_transfer365(b9)
    assert r9["tipo"] == "card_payment" and r9["tarjeta_destino"] == "1635" and r9["monto"] == 99.0

    # 10. Promerica self transfer
    b10 = (
        "Confirmación de transferencia realizada desde Banca Movil por monto de $ 250.00 "
        "aplicado a las cuenta ****7575 cargado a cuenta No. ****7475 el lunes 16 de noviembre de 2026"
    )
    r10 = sc.parse_transfer365(b10)
    assert r10["tipo"] == "self_transfer" and r10["cuenta_origen"] == "7475" and r10["cuenta_destino"] == "7575"


# ── Categorization, cleaning & SQLite dedup helpers ───────────────────────────

def test_categorize_and_clean_helpers():
    old_ids = dict(sc.TECH_CAT_IDS)
    try:
        sc.TECH_CAT_IDS.clear()
        sc.TECH_CAT_IDS["IA - Suscripciones"] = 15
        assert sc.categorize("OPENAI *CHATGPT SUBSCR") == 15
        assert sc.categorize("FARMAVALUE") == 5
        assert sc.categorize("ESTACION DE SERVICIO TEXACO") == 8  # must not match \btac\b
        assert sc.categorize("EXAMEN TAC CEREBRAL") == 5
        assert sc.categorize("NETFLIX.COM") == 2
        assert sc.categorize("CLARO HOGAR") == 6
        assert sc.categorize("SUPER SELECTOS") == 1
        assert sc.categorize("COMERCIO DESCONOCIDO") == 7
    finally:
        sc.TECH_CAT_IDS.clear()
        sc.TECH_CAT_IDS.update(old_ids)

    assert sc.clean_emisor("FARMACIA UNO, S.A. DE C.V.") == "FARMACIA UNO"
    assert sc.clean_comercio("SUPER SELECTOS SANTA ANA SV") == "SUPER SELECTOS"


def test_insert_transaction_and_google_dedup_in_memory():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE transacciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT, monto REAL, clasificacion TEXT, descripcion TEXT,
            quien TEXT, categoria_id INTEGER, tipo_abono_id INTEGER
        )
        """
    )
    # First insert succeeds; second with occurrence=1 is deduped; occurrence=2 inserts legitimately
    assert sc.insert_transaction(conn, "2026-11-10", -1.72, "Gasto", "UBER TRIP", "Josue", 8, 3, occurrence=1) is True
    assert sc.insert_transaction(conn, "2026-11-10", -1.72, "Gasto", "UBER TRIP", "Josue", 8, 3, occurrence=1) is False
    assert sc.insert_transaction(conn, "2026-11-10", -1.72, "Gasto", "UBER TRIP", "Josue", 8, 3, occurrence=2) is True

    # Google Play dedup against existing bank alert ±1 day
    assert sc.insert_transaction(conn, "2026-11-09", -19.99, "Gasto", "GOOGLE *Google One", "Josue", 7, 12) is True
    assert sc.google_tx_already_in_db(conn, "2026-11-10", 19.99, 12, "Google Play — Google AI Pro") is True
    assert sc.google_tx_already_in_db(conn, "2026-11-20", 19.99, 12, "Google Play — Google AI Pro") is False
    conn.close()


def test_himalaya_subprocess_argv_no_shell(monkeypatch, tmp_path):
    from datetime import date
    from types import SimpleNamespace

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if cmd[:3] == ["himalaya", "message", "read"]:
            return SimpleNamespace(stdout="<#part type=text/html><p>Hola</p><#/part>", returncode=0)
        if cmd[:3] == ["himalaya", "envelope", "list"]:
            return SimpleNamespace(
                stdout=(
                    "| ID | FLAGS | SUBJECT | FROM | DATE |\n"
                    "|---|---|---|---|---|\n"
                    "| 42 | Seen | Compra | banco@test | 2026-11-10 12:00-06:00 |\n"
                ),
                returncode=0,
            )
        return SimpleNamespace(stdout="", returncode=0)

    monkeypatch.setattr(sc.subprocess, "run", fake_run)

    # 1. read_email passes exact argv list with shell=False (default)
    body = sc.read_email(123, folder="Bancos/Compras; rm -rf /")
    assert body == "Hola"
    cmd, kwargs = calls[-1]
    assert cmd == ["himalaya", "message", "read", "--folder", "Bancos/Compras; rm -rf /", "123"]
    assert not kwargs.get("shell", False)

    # 2. download_attachments passes exact argv list with shell=False
    dl_dir = str(tmp_path / "dte dir; test")
    sc.download_attachments(456, dl_dir, folder="INBOX")
    cmd, kwargs = calls[-1]
    assert cmd == [
        "himalaya", "attachment", "download",
        "--folder", "INBOX",
        "--downloads-dir", dl_dir,
        "456",
    ]
    assert not kwargs.get("shell", False)

    # 3. _sweep_folder passes exact argv list with shell=False
    found = sc._sweep_folder("Bancos", cutoff=date(2026, 11, 1), page_size=50, max_pages=1)
    assert len(found) == 1 and found[0]["id"] == 42 and found[0]["folder"] == "Bancos"
    cmd, kwargs = calls[-1]
    assert cmd == [
        "himalaya", "envelope", "list",
        "--folder", "Bancos",
        "--page-size", "50",
        "--page", "1",
    ]
    assert not kwargs.get("shell", False)
