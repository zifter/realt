-- Старый номер склеенного объекта: ссылки из Telegram и закладки должны открываться и после склейки.
CREATE TABLE object_alias (
    old_id INTEGER PRIMARY KEY,
    new_id INTEGER NOT NULL REFERENCES object(id),
    at     TEXT NOT NULL
);
CREATE INDEX listing_match_by_b ON listing_match(b);
