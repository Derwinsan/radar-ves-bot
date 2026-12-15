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
POS_GET_URL = f"{BASE_API}/api/posiciones"
POS_INGEST_URL = f"{BASE_API}/api/posiciones/ingestar"
INGEST_TOKEN = "radar-ves-ds-2026"
BINANCE_URL = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"

MI_NICK = "Inversiones-DJS"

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
opener_proxy = urllib.request.build_opener(proxy_handler)
cache_consultas = {}


def parsear_par(item):
    s = str(item).strip()
    if "/" in s:
        a, b = s.split("/", 1)
        return int(float(a)), int(float(b))
    v = int(float(s))
    return v, v


def http_json(url, payload=None, token=None, usar_proxy=False):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    data = None
    method = "GET"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    client = opener_proxy if usar_proxy else urllib.request.build_opener()
    with client.open(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def obtener_config_remota():
    tickets = dict(DEFAULT_TICKETS)
    telegram_activo = True
    try:
        d = http_json(CONFIG_URL, usar_proxy=False)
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


def consultar_top20(trade_type, banco, monto, fiat="VES"):
    clave = (fiat, banco, trade_type, int(monto))
    if clave in cache_consultas:
        return cache_consultas[clave]

    time.sleep(1.1)
    payload = {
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
        "transAmount": str(int(monto))
    }
    try:
        data = http_json(BINANCE_URL, payload=payload, usar_proxy=True)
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
    cache_consultas[clave] = items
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


def consultar_libro_adsbot(trade_type, banco, monto, fiat="VES"):
    fiat_u = (fiat or "USD").upper()
    is_ves = fiat_u == "VES"
    mapa_metodos = {
        "Wally": "Wally Tech",
        "WallyTech": "Wally Tech",
        "MercantilBankPanama": "MercantilBankPanama",
        "Mercantil": "Mercantil",
        "MERCANTIL": "Mercantil",
        "Bancamiga": "Bancamiga",
        "BANCAMIGA": "Bancamiga",
        "Zinli": "Zinli",
        "Global66": "Global66",
    }
    metodo = mapa_metodos.get(banco, banco)
    is_wally = "wally" in metodo.lower()
    pages_to_fetch = 5 if is_wally else 2
    monto_val = float(monto) if monto else 10.0

    clave = (fiat_u, metodo, trade_type, int(monto_val) if is_ves else 0)
    if clave in cache_consultas:
        return cache_consultas[clave]

    todos = []
    vistos = set()
    for page in range(1, pages_to_fetch + 1):
        time.sleep(0.6)
        payload = {
            "page": page,
            "rows": 100,
            "payTypes": [] if is_wally else [metodo],
            "countries": [] if is_ves else ["PA", "VE"],
            "publisherType": "merchant",
            "asset": "USDT",
            "fiat": fiat_u,
            "tradeType": trade_type,
        }
        if is_ves:
            payload["transAmount"] = int(monto_val)

        exito = False
        raw_ads = []
        for intento in range(1, 4):
            try:
                data = http_json(BINANCE_URL, payload=payload, usar_proxy=True)
                raw_ads = data.get("data") or []
                for item in raw_ads:
                    adv = item.get("adv") or {}
                    adv_no = adv.get("advNo")
                    if adv_no and adv_no in vistos:
                        continue
                    if is_wally:
                        methods = adv.get("tradeMethods") or []
                        if not any("wally" in str(m.get("tradeMethodName", "")).lower() for m in methods):
                            continue
                    precio = float(adv.get("price") or 0)
                    if precio <= 0:
                        continue
                    if adv_no:
                        vistos.add(adv_no)
                    advertiser = item.get("advertiser") or {}
                    todos.append({
                        "userNo": str(advertiser.get("userNo") or ""),
                        "nick": str(advertiser.get("nickName") or "").strip(),
                        "precio": precio,
                        "disp": float(adv.get("surplusAmount") or 0),
                        "minBs": float(adv.get("minSingleTransAmount") or 0),
                        "maxBs": float(adv.get("maxSingleTransAmount") or 999999999),
                        "ordenesMes": int(advertiser.get("monthOrderCount") or 0),
                        "tasaExito": float(advertiser.get("monthFinishRate") or 0),
                    })
                exito = True
                break
            except Exception as e:
                if intento == 3:
                    print(f"[WARN] Fallo consultando {fiat_u} {metodo} p.{page}: {e}")
                else:
                    time.sleep(2.0)
        if not exito or not raw_ads:
            break

    cache_consultas[clave] = todos
    return todos


def evaluar_posiciones_reales(hora_ve):
    try:
        resp = http_json(POS_GET_URL, usar_proxy=False)
        reglas = resp.get("reglas", [])
    except Exception as e:
        print(f"[WARN] No se pudieron leer reglas de posiciones: {e}")
        return

    actualizaciones = []
    for r in reglas:
        if not r.get("activa"):
            continue

        lado = str(r.get("lado") or "").upper()
        trade_type = "BUY" if lado == "COMPRA" else "SELL"
        fiat_u = str(r.get("fiat") or "USD").upper()
        monto_usuario = float(r.get("monto") or 10)
        min_price = float(r.get("min") or 0)
        max_price = float(r.get("max") or 999999)
        top_limit = 15 if fiat_u == "VES" else 7

        bruto = consultar_libro_adsbot(trade_type, r["codigo"], monto_usuario, fiat=fiat_u)

        libro_monto = [
            a for a in bruto
            if a["minBs"] <= monto_usuario <= a["maxBs"]
        ]
        libro_monto.sort(key=lambda a: a["precio"], reverse=(trade_type != "BUY"))

        filtrados = [
            a for a in libro_monto
            if min_price <= a["precio"] <= max_price
        ]

        def es_mio(a):
            return a.get("userNo") == "319538093" or a.get("nick", "").lower() == MI_NICK.lower()

        mi_idx_rango = next((i for i, a in enumerate(filtrados) if es_mio(a)), -1)
        mi_idx_libro = next((i for i, a in enumerate(libro_monto) if es_mio(a)), -1)
        mi_ad_ref = (
            filtrados[mi_idx_rango]
            if mi_idx_rango != -1
            else (libro_monto[mi_idx_libro] if mi_idx_libro != -1 else None)
        )

        top_slice = filtrados[:top_limit]
        lista_vista = []
        for idx_r, a in enumerate(top_slice, start=1):
            lista_vista.append({
                "pos": idx_r,
                "nick": a["nick"],
                "disp": f"{int(round(a['disp']))} USDT",
                "tasaNum": a["precio"],
                "mio": es_mio(a),
            })

        lider = top_slice[0] if top_slice else (libro_monto[0] if libro_monto else None)

        actualizaciones.append({
            "id": r["id"],
            "puesto": (mi_idx_rango + 1) if mi_idx_rango != -1 else None,
            "miTasaNum": mi_ad_ref["precio"] if mi_ad_ref else None,
            "liderNick": lider["nick"] if lider else None,
            "liderTasaNum": lider["precio"] if lider else None,
            "totalEnRango": len(filtrados),
            "lista": lista_vista,
            "actualizadoVe": hora_ve,
        })

    if actualizaciones:
        try:
            res_ing = http_json(POS_INGEST_URL, payload={"posiciones": actualizaciones}, token=INGEST_TOKEN, usar_proxy=False)
            print(f"[{hora_ve}] Posiciones actualizadas en D1:", res_ing)
        except Exception as e:
            print(f"[WARN] Error enviando posiciones a D1: {e}")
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
            compra = consultar_top20("SELL", banco, m_compra, fiat="VES")
            venta = consultar_top20("BUY", banco, m_venta, fiat="VES")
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
            compra = consultar_top20("SELL", codigo_p2p, m_compra, fiat="USD")
            venta = consultar_top20("BUY", codigo_p2p, m_venta, fiat="USD")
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

    try:
        res_cf = http_json(INGEST_URL, payload={"registros": registros}, token=INGEST_TOKEN, usar_proxy=False)
        print(f"[{hora_ve}] Respuesta Cloudflare ({len(registros)} regs):", res_cf)
    except Exception as e:
        print(f"[WARN] Error enviando registros a Cloudflare: {e}")

    # Actualizar posiciones reales de Inversiones-DJS reutilizando caché de consultas
    evaluar_posiciones_reales(hora_ve)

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

