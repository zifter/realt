-- Объект, который, вероятно, повторяет другой, но доказать это нечем: не показываем и в расчётах не учитываем.
CREATE TABLE IF NOT EXISTS object_twin (
    object_id INTEGER PRIMARY KEY REFERENCES object(id),
    twin_id   INTEGER NOT NULL REFERENCES object(id),
    score     REAL NOT NULL,
    reasons   TEXT NOT NULL,
    at        TEXT NOT NULL -- с какого времени
);
