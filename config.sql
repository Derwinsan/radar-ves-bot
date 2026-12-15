CREATE TABLE IF NOT EXISTS config_radar (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  montos_ves TEXT NOT NULL DEFAULT '10000,20000',
  montos_usd TEXT NOT NULL DEFAULT '100'
);
INSERT OR IGNORE INTO config_radar (id, montos_ves, montos_usd) VALUES (1, '10000,20000', '100');
