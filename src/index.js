const INGEST_TOKEN = "radar-ves-ds-2026";

const DEFAULT_TICKETS = {
  BANCAMIGA: ["10000/20000"],
  MERCANTIL: ["10000/20000"],
  MercantilBankPanama: ["10/100"],
  WallyTech: ["10/20"],
  Zinli: ["100/100"],
  Global66: ["10/10"]
};

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const cors = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
      "Content-Type": "application/json"
    };

    if (request.method === "OPTIONS") return new Response(null, { headers: cors });

    // 1. CONFIGURACIÓN GLOBAL Y TELEGRAM ON/OFF
    if (url.pathname === "/api/config") {
      if (request.method === "POST") {
        const auth = request.headers.get("Authorization") || "";
        if (auth !== `Bearer ${INGEST_TOKEN}`) {
          return new Response(JSON.stringify({ ok: false, error: "No autorizado" }), { status: 401, headers: cors });
        }
        const body = await request.json();

        const current = await env.DB.prepare("SELECT tickets_json, telegram_activo FROM config_radar WHERE id = 1").first();
        let tickets = { ...DEFAULT_TICKETS };
        if (current && current.tickets_json) {
          try {
            const parsed = JSON.parse(current.tickets_json);
            for (const key of Object.keys(DEFAULT_TICKETS)) {
              if (Array.isArray(parsed[key]) && parsed[key].length) tickets[key] = parsed[key].map(String);
            }
          } catch (e) {}
        }

        if (body.tickets && typeof body.tickets === "object") {
          for (const [key, defList] of Object.entries(DEFAULT_TICKETS)) {
            if (Array.isArray(body.tickets[key])) {
              const arr = body.tickets[key].map(x => String(x).trim()).filter(Boolean);
              tickets[key] = arr.length ? arr : defList;
            }
          }
        }

        const telegramActivo = typeof body.telegramActivo === "boolean"
          ? (body.telegramActivo ? 1 : 0)
          : (current && typeof current.telegram_activo === "number" ? current.telegram_activo : 1);

        await env.DB.prepare(
          `INSERT INTO config_radar (id, montos_ves, montos_usd, tickets_json, telegram_activo)
           VALUES (1, '10000,20000', '100', ?, ?)
           ON CONFLICT(id) DO UPDATE SET
             tickets_json = excluded.tickets_json,
             telegram_activo = excluded.telegram_activo`
        ).bind(JSON.stringify(tickets), telegramActivo).run();

        return new Response(JSON.stringify({ ok: true, tickets, telegramActivo: Boolean(telegramActivo) }), { headers: cors });
      }

      const row = await env.DB.prepare("SELECT tickets_json, telegram_activo FROM config_radar WHERE id = 1").first();
      let tickets = { ...DEFAULT_TICKETS };
      let telegramActivo = true;

      if (row) {
        if (typeof row.telegram_activo === "number") telegramActivo = row.telegram_activo === 1;
        if (row.tickets_json) {
          try {
            const parsed = JSON.parse(row.tickets_json);
            for (const key of Object.keys(DEFAULT_TICKETS)) {
              if (Array.isArray(parsed[key]) && parsed[key].length) tickets[key] = parsed[key].map(String);
            }
          } catch (e) {}
        }
      }

      return new Response(JSON.stringify({ ok: true, tickets, telegramActivo }), { headers: cors });
    }

    // 2. POSICIONES Y REGLAS DE INVERSIONES-DJS
    if (url.pathname === "/api/posiciones" && request.method === "GET") {
      const { results } = await env.DB.prepare("SELECT * FROM alertas_posiciones ORDER BY banco ASC, lado ASC").all();
      const reglas = results.map(r => ({
        id: r.id,
        codigo: r.codigo,
        banco: r.banco,
        fiat: r.fiat,
        lado: r.lado,
        min: r.min_tasa,
        max: r.max_tasa,
        monto: r.monto,
        activa: r.activa === 1,
        puesto: r.puesto,
        miTasaNum: r.mi_tasa,
        liderNick: r.lider_nick,
        liderTasaNum: r.lider_tasa,
        totalEnRango: r.total_en_rango || 0,
        lista: JSON.parse(r.lista_json || "[]"),
        actualizadoVe: r.actualizado_ve || "--:--"
      }));
      return new Response(JSON.stringify({ ok: true, reglas }), { headers: cors });
    }

    if (url.pathname === "/api/posiciones/regla" && request.method === "POST") {
      const auth = request.headers.get("Authorization") || "";
      if (auth !== `Bearer ${INGEST_TOKEN}`) {
        return new Response(JSON.stringify({ ok: false, error: "No autorizado" }), { status: 401, headers: cors });
      }
      const body = await request.json();
      if (typeof body.activa === "boolean" && body.id && body.min === undefined) {
        await env.DB.prepare("UPDATE alertas_posiciones SET activa = ? WHERE id = ?")
          .bind(body.activa ? 1 : 0, body.id).run();
      } else if (body.id) {
        const reglaActual = await env.DB.prepare(
          "SELECT fiat, codigo, banco FROM alertas_posiciones WHERE id = ?"
        ).bind(body.id).first();

        if (!reglaActual) {
          return new Response(JSON.stringify({ ok: false, error: "Regla no encontrada en D1" }), { status: 404, headers: cors });
        }

        const fiatDb = String(reglaActual.fiat || "").toUpperCase();
        const codigoDb = String(reglaActual.codigo || "");
        const nombreDb = String(reglaActual.banco || codigoDb);
        const minNum = Number(body.min);
        const maxNum = Number(body.max);
        const montoNum = Number(body.monto);

        const bancosVES = ["BANCAMIGA", "MERCANTIL"];
        const bancosUSD = ["MercantilBankPanama", "Global66", "WallyTech", "Zinli"];

        if (fiatDb === "VES" && !bancosVES.includes(codigoDb)) {
          return new Response(JSON.stringify({ ok: false, error: `${nombreDb} no maneja VES (Bolívares)` }), { status: 400, headers: cors });
        }
        if (fiatDb === "USD" && !bancosUSD.includes(codigoDb)) {
          return new Response(JSON.stringify({ ok: false, error: `${nombreDb} no maneja USD (Dólares)` }), { status: 400, headers: cors });
        }
        if (!Number.isFinite(montoNum) || montoNum <= 0) {
          return new Response(JSON.stringify({ ok: false, error: "Monto ticket inválido" }), { status: 400, headers: cors });
        }
        if (fiatDb === "VES" && montoNum < 1000) {
          return new Response(JSON.stringify({ ok: false, error: `Monto Bs ${montoNum} no válido para VES (mínimo Bs 1000)` }), { status: 400, headers: cors });
        }
        if (fiatDb === "USD" && montoNum > 5000) {
          return new Response(JSON.stringify({ ok: false, error: `Monto $${montoNum} inválido para USD` }), { status: 400, headers: cors });
        }
        if (!Number.isFinite(minNum) || !Number.isFinite(maxNum) || minNum <= 0 || maxNum <= 0 || minNum >= maxNum) {
          return new Response(JSON.stringify({ ok: false, error: "Rango de tasas inválido (min debe ser menor que max)" }), { status: 400, headers: cors });
        }
        if (fiatDb === "VES" && (minNum < 50 || maxNum < 50)) {
          return new Response(JSON.stringify({ ok: false, error: `Rango ${minNum}-${maxNum} inválido para VES` }), { status: 400, headers: cors });
        }
        if (fiatDb === "USD" && (minNum > 10 || maxNum > 10)) {
          return new Response(JSON.stringify({ ok: false, error: `Rango ${minNum}-${maxNum} inválido para USD` }), { status: 400, headers: cors });
        }

        await env.DB.prepare(
          `UPDATE alertas_posiciones SET min_tasa = ?, max_tasa = ?, monto = ?, activa = ? WHERE id = ?`
        ).bind(minNum, maxNum, montoNum, body.activa ? 1 : 0, body.id).run();
      }
      return new Response(JSON.stringify({ ok: true }), { headers: cors });
    }

    if (url.pathname === "/api/posiciones/ingestar" && request.method === "POST") {
      const auth = request.headers.get("Authorization") || "";
      if (auth !== `Bearer ${INGEST_TOKEN}`) {
        return new Response(JSON.stringify({ ok: false, error: "No autorizado" }), { status: 401, headers: cors });
      }
      const body = await request.json();
      const items = body.posiciones || [];
      for (const p of items) {
        await env.DB.prepare(
          `UPDATE alertas_posiciones
           SET puesto = ?, mi_tasa = ?, lider_nick = ?, lider_tasa = ?, total_en_rango = ?, lista_json = ?, actualizado_ve = ?
           WHERE id = ?`
        ).bind(
          p.puesto ?? null,
          p.miTasaNum ?? null,
          p.liderNick ?? null,
          p.liderTasaNum ?? null,
          p.totalEnRango ?? 0,
          JSON.stringify(p.lista || []),
          p.actualizadoVe || "",
          p.id
        ).run();
      }
      return new Response(JSON.stringify({ ok: true, actualizadas: items.length }), { headers: cors });
    }

    // 2B. DISPARAR WORKFLOW DE GITHUB ACTIONS PARA ESCANEO INMEDIATO
    if (url.pathname === "/api/posiciones/escanear" && request.method === "POST") {
      const auth = request.headers.get("Authorization") || "";
      if (auth !== `Bearer ${INGEST_TOKEN}`) {
        return new Response(JSON.stringify({ ok: false, error: "No autorizado" }), { status: 401, headers: cors });
      }
      if (!env.GITHUB_PAT) {
        return new Response(JSON.stringify({ ok: false, error: "Falta configurar GITHUB_PAT en el Worker" }), { status: 500, headers: cors });
      }
      let body = {};
      try { body = await request.json(); } catch (e) {}

      const ghOwner = body?.owner || "Derwinsan";
      const ghRepo = body?.repo || "radar-ves-bot";
      const ghWorkflow = body?.workflow || "radar.yml";
      const ghRef = body?.ref || "main";

      const ghRes = await fetch(
        `https://api.github.com/repos/${ghOwner}/${ghRepo}/actions/workflows/${ghWorkflow}/dispatches`,
        {
          method: "POST",
          headers: {
            "Authorization": `Bearer ${env.GITHUB_PAT}`,
            "Accept": "application/vnd.github+json",
            "User-Agent": "radar-ves-worker",
            "Content-Type": "application/json"
          },
          body: JSON.stringify({ ref: ghRef })
        }
      );

      if (!ghRes.ok) {
        const errTxt = await ghRes.text();
        return new Response(JSON.stringify({ ok: false, error: `GitHub API (${ghRes.status}): ${errTxt}` }), { status: 502, headers: cors });
      }

      return new Response(JSON.stringify({ ok: true, disparado: true }), { headers: cors });
    }

    // 3. INGESTA HISTÓRICA SPREADS
    if (url.pathname === "/api/ingestar" && request.method === "POST") {
      const auth = request.headers.get("Authorization") || "";
      if (auth !== `Bearer ${INGEST_TOKEN}`) {
        return new Response(JSON.stringify({ ok: false, error: "No autorizado" }), { status: 401, headers: cors });
      }

      const body = await request.json();
      const registros = body.registros || [];
      let guardados = 0;

      for (const r of registros) {
        if (!r.compraTop10?.length || !r.ventaTop10?.length) continue;
        const compraTop1 = r.compraTop10[0].precio;
        const ventaTop1 = r.ventaTop10[0].precio;
        const spreadTop1Pct = Number((((ventaTop1 - compraTop1) / compraTop1) * 100).toFixed(3));

        await env.DB.prepare(
          `INSERT INTO radar_ves (ts, hora_ve, banco, monto_bs, compra_top1, venta_top1, spread_top1_pct, top10_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)`
        ).bind(
          r.ts, r.horaVe, r.banco, r.monto,
          compraTop1, ventaTop1, spreadTop1Pct,
          JSON.stringify({ compra: r.compraTop10, venta: r.ventaTop10 })
        ).run();
        guardados++;
      }

      // Vaciar top10_json de registros con más de 7 días (conserva horas, tasas y spreads)
      const limiteJsonMs = Date.now() - (7 * 24 * 60 * 60 * 1000);
      await env.DB.prepare(
        "UPDATE radar_ves SET top10_json = '[]' WHERE ts < ? AND top10_json != '[]'"
      ).bind(limiteJsonMs).run();

      // Mantener borrado físico a los 60 días
      const limiteRetencionMs = Date.now() - (60 * 24 * 60 * 60 * 1000);
      await env.DB.prepare("DELETE FROM radar_ves WHERE ts < ?").bind(limiteRetencionMs).run();

      return new Response(JSON.stringify({ ok: true, guardados }), { headers: cors });
    }

    // 4. RESUMEN HISTÓRICO Y FILTRO MINORISTA
    if (url.pathname === "/api/resumen") {
      const banco = url.searchParams.get("banco") || "BANCAMIGA";
      const monto = Number(url.searchParams.get("monto") || 20000);
      const dias = Math.min(Number(url.searchParams.get("dias") || 3), 14);
      const maxOrdenes = Number(url.searchParams.get("maxOrdenes") || 999999);
      const maxUsdt = Number(url.searchParams.get("maxUsdt") || 999999);
      const desde = Date.now() - dias * 24 * 60 * 60 * 1000;

      const { results } = await env.DB.prepare(
        `SELECT ts, hora_ve, compra_top1, venta_top1, spread_top1_pct, top10_json
         FROM radar_ves
         WHERE banco = ? AND monto_bs = ? AND ts >= ?
         ORDER BY ts ASC`
      ).bind(banco, monto, desde).all();

      const porFranja = {};
      const rankingCompetidores = {};

      const series = results.map(row => {
        const parsed = JSON.parse(row.top10_json || '{"compra":[],"venta":[]}');
        const libro = {
          compra: Array.isArray(parsed.compra) ? parsed.compra : [],
          venta: Array.isArray(parsed.venta) ? parsed.venta : []
        };
        const esMonstruo = a => a.ordenesMes > maxOrdenes || a.disp > maxUsdt;

        [...libro.compra, ...libro.venta].forEach(a => {
          if (!rankingCompetidores[a.nick]) {
            rankingCompetidores[a.nick] = { nick: a.nick, apariciones: 0, ordenesMes: a.ordenesMes, maxUsdtVisto: 0 };
          }
          rankingCompetidores[a.nick].apariciones += 1;
          rankingCompetidores[a.nick].ordenesMes = Math.max(rankingCompetidores[a.nick].ordenesMes, a.ordenesMes);
          rankingCompetidores[a.nick].maxUsdtVisto = Math.max(rankingCompetidores[a.nick].maxUsdtVisto, a.disp);
        });

        const cFiltrado = libro.compra.find(a => !esMonstruo(a)) || libro.compra[libro.compra.length - 1];
        const vFiltrado = libro.venta.find(a => !esMonstruo(a)) || libro.venta[libro.venta.length - 1];

        const compraPrecio = cFiltrado ? cFiltrado.precio : row.compra_top1;
        const ventaPrecio = vFiltrado ? vFiltrado.precio : row.venta_top1;
        const spreadFiltradoPct = (cFiltrado && vFiltrado)
          ? Number((((ventaPrecio - compraPrecio) / compraPrecio) * 100).toFixed(3))
          : row.spread_top1_pct;

        const franja = row.hora_ve.slice(0, 2) + ":00";
        if (!porFranja[franja]) porFranja[franja] = { franja, suma: 0, max: -99, n: 0 };
        porFranja[franja].suma += spreadFiltradoPct;
        porFranja[franja].max = Math.max(porFranja[franja].max, spreadFiltradoPct);
        porFranja[franja].n += 1;

        return {
          ts: row.ts,
          hora_ve: row.hora_ve,
          compra_top1: row.compra_top1,
          venta_top1: row.venta_top1,
          spread_top1_pct: row.spread_top1_pct,
          compra_filtrada: compraPrecio,
          venta_filtrada: ventaPrecio,
          spread_filtrado_pct: spreadFiltradoPct
        };
      });

      const mejoresHoras = Object.values(porFranja)
        .map(f => ({
          franja: f.franja,
          spread_prom: Number((f.suma / f.n).toFixed(2)),
          spread_max: Number(f.max.toFixed(2)),
          muestras: f.n
        }))
        .sort((a, b) => b.spread_prom - a.spread_prom);

      const topCompetidores = Object.values(rankingCompetidores)
        .sort((a, b) => b.apariciones - a.apariciones)
        .slice(0, 15);

      const ultimo = results.length > 0 ? JSON.parse(results[results.length - 1].top10_json) : null;

      return new Response(JSON.stringify({
        ok: true,
        banco,
        monto,
        muestras: series.length,
        mejoresHoras,
        topCompetidores,
        ultimoTop10: ultimo,
        series
      }), { headers: cors });
    }

    return new Response(JSON.stringify({ ok: true, servicio: "Radar Global + Posiciones D1" }), { headers: cors });
  }
};