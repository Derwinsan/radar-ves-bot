import os
import time
import urllib.request
import urllib.parse
import json
from datetime import datetime, timezone, timedelta

PROXY_URL = os.environ["RESIDENTIAL_PROXY"]
INGEST_URL = "https://radar-ves-api.radarves-ds.workers.dev/api/ingestar"
INGEST_TOKEN = "radar-ves-ds-2026"
BINANCE_URL = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

UMBRAL_SPREAD_VES = 2.20
UMBRAL_NETO_USD = 0.80

PASARELAS_USD = {
    "Mercantil PA": "MercantilBankPanama",
    "Wally": "WallyTech",
    "Zinli": "Zinli",
    "Global66": "Global66"
}

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

proxy_handler = urllib.request.ProxyHandler({"http": PROXY_URL, "https": PROXY_URL})
opener = urllib.request.build_opener(proxy_handler)


def consultar_top10(trade_type, banco, monto, fiat="VES"):
    payload = json.dumps({
        "fiat": fiat,
        "page": 1,
        "rows": 20,
        "tradeType": trade_type,
        "asset": "USDT",
        "countries": [],
        "proMerchantAds": False,
        "shieldMerchantAds": False,
        "publisherType": "merchant",
        "payTypes": [banco],
        "transAmount": str(monto)
    }).encode("utf-8")

    req = urllib.request.Request(
        BINANCE_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Accept": "*/*",
            "clienttype": "web",
            "User-Agent": UA
        },
        method="POST"
    )
    try:
        with opener.open(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"[WARN] Error consultando {fiat} {banco} ({trade_type}): {e}")
        return []

    items = []
    for idx, item in enumerate(data.get("data", []), start=1):
        precio = float(item["adv"]["price"])
        if precio > 0:
            items.append({
                "pos": idx,
                "nick": item["advertiser"]["nickName"],
                "precio": precio,
                "disp": float(item["adv"]["surplusAmount"]),
                "minBs": float(item["adv"]["minSingleTransAmount"]),
                "maxBs": float(item["adv"]["maxSingleTransAmount"]),
                "ordenesMes": int(item["advertiser"]["monthOrderCount"]),
                "tasaExito": float(item["advertiser"]["monthFinishRate"])
            })
    return items


def enviar_telegram(mensaje):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print("[INFO] Telegram no configurado; omitiendo envío de alerta.")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = urllib.parse.urlencode({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": mensaje,
        "parse_mode": "HTML"
    }).encode("utf-8")

    req = urllib.request.Request(url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            print("[OK] Alerta Telegram enviada:", resp.status)
    except Exception as e:
        print(f"[WARN] Fallo enviando alerta a Telegram: {e}")


def main():
    tz_ve = timezone(timedelta(hours=-4))
    ahora = datetime.now(tz_ve)
    ts = int(time.time() * 1000)
    hora_ve = ahora.strftime("%H:%M")

    registros = []
    alertas_ves = []

    # 1. Escaneo principal VES
    for banco in ["BANCAMIGA", "MERCANTIL"]:
        for monto in [10000, 20000]:
            venta = consultar_top10("BUY", banco, monto, fiat="VES")
            compra = consultar_top10("SELL", banco, monto, fiat="VES")
            if venta and compra:
                registros.append({
                    "ts": ts,
                    "horaVe": hora_ve,
                    "banco": banco,
                    "monto": monto,
                    "compraTop10": compra,
                    "ventaTop10": venta
                })

                p_compra = compra[0]["precio"]
                p_venta = venta[0]["precio"]
                spread_pct = ((p_venta - p_compra) / p_compra) * 100

                if spread_pct >= UMBRAL_SPREAD_VES:
                    alertas_ves.append(
                        f"• <b>{banco} ({monto:,} Bs)</b>: Spread <b>{spread_pct:.2f}%</b>\n"
                        f"  Compra: <code>{p_compra:.2f}</code> | Venta: <code>{p_venta:.2f}</code>"
                    )

    # 2. Escaneo USD (4 pasarelas) y agregado a registros D1
    libros_usd = {}
    for nombre, codigo_p2p in PASARELAS_USD.items():
        venta = consultar_top10("BUY", codigo_p2p, 100, fiat="USD")
        compra = consultar_top10("SELL", codigo_p2p, 100, fiat="USD")
        if venta and compra:
            registros.append({
                "ts": ts,
                "horaVe": hora_ve,
                "banco": codigo_p2p,
                "monto": 100,
                "compraTop10": compra,
                "ventaTop10": venta
            })
            libros_usd[nombre] = {
                "p_compra": compra[0]["precio"],
                "p_venta": venta[0]["precio"]
            }

    # 3. Evaluación de Matriz USD
    cruces_usd = []
    costo_friccion_pct = 0.514
    for origen, datos_orig in libros_usd.items():
        for destino, datos_dest in libros_usd.items():
            if origen == destino:
                continue
            p_in = datos_orig["p_compra"]
            p_out = datos_dest["p_venta"]
            spread_bruto = ((p_out - p_in) / p_in) * 100
            spread_neto = spread_bruto - costo_friccion_pct
            if spread_neto >= UMBRAL_NETO_USD:
                cruces_usd.append({
                    "ruta": f"{origen} -> {destino}",
                    "p_in": p_in,
                    "p_out": p_out,
                    "bruto": round(spread_bruto, 2),
                    "neto": round(spread_neto, 2)
                })
    cruces_usd.sort(key=lambda x: x["neto"], reverse=True)

    # 4. Ingesta conjunta (VES + USD) en Cloudflare D1
    body = json.dumps({"registros": registros}).encode("utf-8")
    req_ingest = urllib.request.Request(
        INGEST_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": UA,
            "Authorization": f"Bearer {INGEST_TOKEN}"
        },
        method="POST"
    )
    with opener.open(req_ingest, timeout=20) as r:
        print(f"[{hora_ve}] Respuesta Cloudflare ({len(registros)} regs):", r.read().decode("utf-8"))

    # 5. Alerta consolidada a Telegram
    if alertas_ves or cruces_usd:
        bloques = [f"🚨 <b>RADAR P2P ({hora_ve} VE)</b>"]
        if alertas_ves:
            bloques.append("\n🇻🇪 <b>Oportunidades VES:</b>\n" + "\n".join(alertas_ves))
        if cruces_usd:
            lineas_usd = [
                f"• <b>{c['ruta']}</b>: Neto <b>+{c['neto']}%</b> (Bruto {c['bruto']}%)\n"
                f"  In: <code>{c['p_in']:.4f}</code> -> Out: <code>{c['p_out']:.4f}</code>"
                for c in cruces_usd[:3]
            ]
            bloques.append("\n💵 <b>Cruces USD Rentables:</b>\n" + "\n".join(lineas_usd))
        enviar_telegram("\n".join(bloques))


if __name__ == "__main__":
    main()
