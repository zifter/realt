-- Offer поменял подписи, и собственный номер объявления попал в базу как номер агентства. Убираем его и читаем карточку
-- заново (ingest.REREAD): настоящий номер теперь в «Ref. ID».
DELETE FROM listing_fact WHERE field='refs' AND listing_id IN
    (SELECT id FROM listing WHERE source='offer' AND json_extract(current, '$.refs[0]')=key);
UPDATE listing SET current=json_remove(current, '$.refs'), detail_at='2026-01-01T00:00:00+00:00', detail_attempts=0
WHERE source='offer' AND json_extract(current, '$.refs[0]')=key;
