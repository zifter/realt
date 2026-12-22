-- Прогоны и состояние источников ------------------------------------------------
CREATE TABLE run (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL,                 -- collect | import | backfill
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL DEFAULT 'running', -- running | ok | partial | failed | interrupted
    stats       TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE source_run (
    id           INTEGER PRIMARY KEY,
    run_id       INTEGER NOT NULL REFERENCES run(id),
    source       TEXT NOT NULL,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    status       TEXT NOT NULL DEFAULT 'running', -- ok | partial | blocked | backoff | failed
    requests     INTEGER NOT NULL DEFAULT 0,
    bytes        INTEGER NOT NULL DEFAULT 0,
    stats        TEXT NOT NULL DEFAULT '{}',
    error        TEXT
);
CREATE INDEX source_run_by_source ON source_run(source, id);
CREATE TABLE source_state (
    source        TEXT PRIMARY KEY,
    backoff_until TEXT,
    backoff_step  INTEGER NOT NULL DEFAULT 0,
    last_ok_at    TEXT,
    last_error    TEXT,
    last_error_at TEXT,
    cursor        TEXT
);
CREATE TABLE segment_scan (
    source      TEXT NOT NULL,
    segment     TEXT NOT NULL,
    run_id      INTEGER NOT NULL REFERENCES run(id),
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    complete    INTEGER NOT NULL DEFAULT 0,
    suspicious  INTEGER NOT NULL DEFAULT 0,
    seen        INTEGER NOT NULL DEFAULT 0,
    total       INTEGER,
    pages       INTEGER,
    PRIMARY KEY (source, segment, run_id)
);
CREATE TABLE http_validator (
    url           TEXT PRIMARY KEY,
    etag          TEXT,
    last_modified TEXT,
    fetched_at    TEXT NOT NULL
);

-- Объявления ---------------------------------------------------------------------
-- Физический объект: одно или несколько объявлений из разных источников.
CREATE TABLE object (
    id         INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL
);
CREATE TABLE listing (
    id               INTEGER PRIMARY KEY,
    source           TEXT NOT NULL,
    key              TEXT NOT NULL,
    url              TEXT NOT NULL,
    object_id        INTEGER REFERENCES object(id),
    segment          TEXT,
    status           TEXT NOT NULL DEFAULT 'active', -- active | missing | removed
    status_reason    TEXT,
    status_at        TEXT NOT NULL,
    first_seen       TEXT NOT NULL,
    last_seen        TEXT NOT NULL,                  -- последний раз видели живым (каталог или карточка)
    detail_at        TEXT,
    detail_attempts  INTEGER NOT NULL DEFAULT 0,
    next_check_at    TEXT,
    missing_scans    INTEGER NOT NULL DEFAULT 0,
    current          TEXT NOT NULL DEFAULT '{}',     -- действующие значения полей (json)
    UNIQUE (source, key)
);
CREATE INDEX listing_by_object ON listing(object_id);
CREATE INDEX listing_by_status ON listing(source, status);
-- Сырое значение и источник каждого поля.
CREATE TABLE listing_fact (
    listing_id INTEGER NOT NULL REFERENCES listing(id) ON DELETE CASCADE,
    field      TEXT NOT NULL,
    origin     TEXT NOT NULL,
    value      TEXT NOT NULL,
    raw        TEXT NOT NULL,
    first_at   TEXT NOT NULL,
    last_at    TEXT NOT NULL,
    PRIMARY KEY (listing_id, field, origin)
) WITHOUT ROWID;
CREATE TABLE event (
    id         INTEGER PRIMARY KEY,
    listing_id INTEGER NOT NULL REFERENCES listing(id) ON DELETE CASCADE,
    run_id     INTEGER REFERENCES run(id),
    at         TEXT NOT NULL,
    kind       TEXT NOT NULL, -- new | price_down | price_up | changed | missing | removed | returned
    field      TEXT,
    old        TEXT,
    new        TEXT
);
CREATE INDEX event_by_listing ON event(listing_id, id);
CREATE INDEX event_by_time ON event(at);
CREATE TABLE price_point (
    listing_id INTEGER NOT NULL REFERENCES listing(id) ON DELETE CASCADE,
    at         TEXT NOT NULL,
    price_eur  INTEGER NOT NULL,
    vat        TEXT,
    PRIMARY KEY (listing_id, at)
) WITHOUT ROWID;
-- Почему два объявления признаны одним объектом (или похожими).
CREATE TABLE listing_match (
    a       INTEGER NOT NULL REFERENCES listing(id) ON DELETE CASCADE,
    b       INTEGER NOT NULL REFERENCES listing(id) ON DELETE CASCADE,
    verdict TEXT NOT NULL, -- same | maybe
    score   REAL NOT NULL,
    reasons TEXT NOT NULL,
    at      TEXT NOT NULL,
    PRIMARY KEY (a, b)
) WITHOUT ROWID;

-- Ежедневные срезы рынка: из них со временем получится собственный тренд.
CREATE TABLE market_snapshot (
    day     TEXT NOT NULL,
    segment TEXT NOT NULL,
    metric  TEXT NOT NULL,
    value   REAL NOT NULL,
    n       INTEGER NOT NULL,
    PRIMARY KEY (day, segment, metric)
) WITHOUT ROWID;

-- Очередь карточек в Telegram ------------------------------------------------------
CREATE TABLE outbox (
    id           INTEGER PRIMARY KEY,
    dedupe_key   TEXT NOT NULL UNIQUE,
    batch        TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    payload      TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending', -- pending | sending | sent | failed | expired | unknown
    attempts     INTEGER NOT NULL DEFAULT 0,
    next_try_at  TEXT,
    sent_at      TEXT,
    message_id   INTEGER,
    error        TEXT
);
-- Что уже показывали семье: повтор только при значимом изменении.
CREATE TABLE digest_shown (
    object_id INTEGER NOT NULL,
    shown_at  TEXT NOT NULL,
    price_eur INTEGER,
    reason    TEXT NOT NULL,
    PRIMARY KEY (object_id, shown_at)
) WITHOUT ROWID;
