CREATE TABLE IF NOT EXISTS radar_ves (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  hora_ve TEXT NOT NULL,
  banco TEXT NOT NULL,
  monto_bs INTEGER NOT NULL,
  compra_top1 REAL NOT NULL,
  venta_top1 REAL NOT NULL,
  spread_top1_pct REAL NOT NULL,
  top10_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_radar_filtro ON radar_ves(banco, monto_bs, ts);
