import os
import time
import urllib.request
import json
from datetime import datetime, timezone, timedelta

PROXY_URL = os.environ["RESIDENTIAL_PROXY"]
INGEST_URL = "https://radar-ves-api.radarves-ds.workers.dev/api/ingestar"
INGEST_TOKEN = "radar-ves-ds-2026"
BINANCE_URL = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

proxy_handler = urllib.request.ProxyHandler({"http": PROXY_URL, "https": PROXY_URL})
opener = urllib.request.build_opener(proxy_handler)

def consultar_top10(trade_type, banco, monto):
    payload = json.dumps({
        "fiat": "VES",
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
    with opener.open(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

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

def main():
    tz_ve = timezone(timedelta(hours=-4))
    ahora = datetime.now(tz_ve)
    ts = int(time.time() * 1000)
    hora_ve = ahora.strftime("%H:%M")

    registros = []
    for banco in ["BANCAMIGA", "MERCANTIL"]:
        for monto in [10000, 20000]:
            venta = consultar_top10("BUY", banco, monto)
            compra = consultar_top10("SELL", banco, monto)
            if venta and compra:
                registros.append({
                    "ts": ts,
                    "horaVe": hora_ve,
                    "banco": banco,
                    "monto": monto,
                    "compraTop10": compra,
                    "ventaTop10": venta
                })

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
        print(f"[{hora_ve}] Respuesta Cloudflare:", r.read().decode("utf-8"))

if __name__ == "__main__":
    main()

