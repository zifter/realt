-- Место объекта: одна лучшая точка со способом и радиусом ошибки. Считает realt.locate после склейки.
-- Здесь точка как есть; на сайт жильё от собственников попадает огрублённым (analytics/items.py).
CREATE TABLE IF NOT EXISTS object_place (
    object_id  INTEGER PRIMARY KEY REFERENCES object(id) ON DELETE CASCADE,
    lat        REAL NOT NULL,
    lng        REAL NOT NULL,
    level      TEXT NOT NULL,               -- complex | street | quarter | area
    radius_m   INTEGER NOT NULL,
    method     TEXT NOT NULL,               -- name | agree | street | source | project | area
    confidence TEXT NOT NULL,               -- high | medium | low
    source     TEXT,                        -- источники точки через запятую; osm — открытая карта
    evidence   TEXT NOT NULL DEFAULT '{}',
    at         TEXT NOT NULL                -- когда место стало таким
);
-- Чьим точкам на карте верим: ошибка против точек других агентств для тех же проектов.
CREATE TABLE IF NOT EXISTS seller_pin (
    seller   TEXT PRIMARY KEY,
    trusted  INTEGER NOT NULL,
    projects INTEGER NOT NULL,
    median_m INTEGER NOT NULL,
    p90_m    INTEGER NOT NULL,
    center_m INTEGER NOT NULL,              -- ошибка центра района на тех же проектах
    at       TEXT NOT NULL
) WITHOUT ROWID;
