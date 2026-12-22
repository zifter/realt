-- Журнал шагов эксплуатации: выгрузка, публикация, копия, рассылка. По нему судит проверка здоровья.
CREATE TABLE job (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL DEFAULT 'running', -- running | ok | failed | skipped
    detail      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX job_by_name ON job(name, id);
