import os
import time
import urllib.request
import urllib.parse
import json
from datetime import datetime, timezone, timedelta

PROXY_URL = os.environ["RESIDENTIAL_PROXY"]
BASE_API = "https://radar-ves-api.radarves-ds.workers.dev"
INGEST_URL = f"{BASE_API}/api/ingestar"
CONFIG_URL = f"{BASE_API}/api/config"
INGEST_TOKEN = "radar-ves-ds-2026"
BINANCE_URL = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

MAX_ORDENES_MES = 1500
MAX_STOCK_USDT = 3000

UMBRAL_SANO_VES = 2.00
UMBRAL_SANO_USD = 1.20

DEFAULT_TICKETS = {
    "BANCAMIGA": ["10000/20000"],
    "MERCANTIL": ["10000/20000"],
    "MercantilBankPanama": ["10/100"],
    "WallyTech": ["10/20"],
    "Zinli": ["100/100"],
    "Global66": ["10/10"]
}

PASARELAS_USD = {
    "Mercantil Panamá": "MercantilBankPanama",
    "Wally": "WallyTech",
    "Zinli": "Zinli",
    "Global66": "Global66"
}

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

proxy_handler = urllib.request.ProxyHandler({"http": PROXY_URL, "https": PROXY_URL})
opener = urllib.request.build_opener(proxy_handler)


def parsear_par(item):
    s = str(item).strip()
    if "/" in s:
        a, b = s.split("/", 1)
        return int(float(a)), int(float(b))
    v = int(float(s))
    return v, v


def obtener_config_remota():
    tickets = dict(DEFAULT_TICKETS)
    telegram_activo = True
    try:
        req = urllib.request.Request(CONFIG_URL, headers={"User-Agent": UA})
        with opener.open(req, timeout=15) as resp:
            d = json.loads(resp.read().decode("utf-8"))
            if d.get("ok"):
                if isinstance(d.get("telegramActivo"), bool):
                    telegram_activo = d["telegramActivo"]
                if isinstance(d.get("tickets"), dict):
                    for k, v in d["tickets"].items():
                        if isinstance(v, list) and v:
                            tickets[k] = [str(x).strip() for x in v if str(x).strip()]
    except Exception as e:
        print(f"[WARN] Usando config por defecto: {e}")
    return tickets, telegram_activo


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
        print(f"[WARN] Error consultando {fiat} {banco} ({trade_type} {monto}): {e}")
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


def filtrar_minorista(lista):
    es_masivo = lambda a: a["ordenesMes"] > MAX_ORDENES_MES or a["disp"] > MAX_STOCK_USDT
    return next((a for a in lista if not es_masivo(a)), lista[-1])


def enviar_telegram(mensaje):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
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

    tickets, telegram_activo = obtener_config_remota()
    print(f"[{hora_ve}] Telegram activo: {telegram_activo} | Pares:", tickets)

    registros = []
    alertas_ves = []
    alertas_usd = []

    for banco in ["BANCAMIGA", "MERCANTIL"]:
        for par_str in tickets.get(banco, ["10000/20000"]):
            m_compra, m_venta = parsear_par(par_str)
            compra = consultar_top10("SELL", banco, m_compra, fiat="VES")
            venta = consultar_top10("BUY", banco, m_venta, fiat="VES")
            if venta and compra:
                clave_monto = m_compra if m_compra == m_venta else int(f"{m_compra}{m_venta}")
                registros.append({
                    "ts": ts,
                    "horaVe": hora_ve,
                    "banco": banco,
                    "monto": clave_monto,
                    "compraTop10": compra,
                    "ventaTop10": venta
                })

                c_min = filtrar_minorista(compra)["precio"]
                v_min = filtrar_minorista(venta)["precio"]
                spread_min = ((v_min - c_min) / c_min) * 100

                if spread_min >= UMBRAL_SANO_VES:
                    sug_c = c_min + 0.05
                    sug_v = v_min - 0.05
                    neto = max(0.0, (((sug_v - sug_c) / sug_c) * 100) - 0.20)
                    etiqueta = f"C:{m_compra:,} / V:{m_venta:,} Bs"
                    alertas_ves.append(
                        f"• <b>{banco} ({etiqueta})</b> · Spread: <b>{spread_min:.2f}%</b>\n"
                        f"  Publicar: C <code>{sug_c:.2f}</code> | V <code>{sug_v:.2f}</code> (+{neto:.2f} USDT/100)"
                    )

    for nombre, codigo_p2p in PASARELAS_USD.items():
        for par_str in tickets.get(codigo_p2p, ["100/100"]):
            m_compra, m_venta = parsear_par(par_str)
            compra = consultar_top10("SELL", codigo_p2p, m_compra, fiat="USD")
            venta = consultar_top10("BUY", codigo_p2p, m_venta, fiat="USD")
            if venta and compra:
                clave_monto = m_compra if m_compra == m_venta else int(f"{m_compra}{m_venta}")
                registros.append({
                    "ts": ts,
                    "horaVe": hora_ve,
                    "banco": codigo_p2p,
                    "monto": clave_monto,
                    "compraTop10": compra,
                    "ventaTop10": venta
                })

                c_min = filtrar_minorista(compra)["precio"]
                v_min = filtrar_minorista(venta)["precio"]
                spread_min = ((v_min - c_min) / c_min) * 100

                if spread_min >= UMBRAL_SANO_USD:
                    sug_c = c_min + 0.0001
                    sug_v = v_min - 0.0001
                    neto = max(0.0, (((sug_v - sug_c) / sug_c) * 100) - 0.30)
                    etiqueta = f"C:{m_compra} / V:{m_venta} USD"
                    alertas_usd.append(
                        f"• <b>{nombre} ({etiqueta})</b> · Spread: <b>{spread_min:.2f}%</b>\n"
                        f"  Publicar: C <code>{sug_c:.4f}</code> | V <code>{sug_v:.4f}</code> (+{neto:.2f} USDT/100)"
                    )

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

    if not telegram_activo:
        print(f"[{hora_ve}] Notificaciones Telegram silenciadas (Modo No Disponible).")
        return

    if alertas_ves or alertas_usd:
        bloques = [f"🟢 <b>OPERAR · SPREAD SANO ({hora_ve} VE)</b>"]
        if alertas_ves:
            bloques.append("\n🇻🇪 <b>VES Minorista (≥ 2.00%):</b>\n" + "\n".join(alertas_ves))
        if alertas_usd:
            bloques.append("\n💵 <b>USD Minorista (≥ 1.20%):</b>\n" + "\n".join(alertas_usd))
        enviar_telegram("\n".join(bloques))
    else:
        print(f"[{hora_ve}] Sin ventanas de SPREAD SANO. Telegram en silencio.")


if __name__ == "__main__":
    main()
