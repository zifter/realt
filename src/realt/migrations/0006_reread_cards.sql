-- Карточки, где раньше неверно прочитали спальни, откроем ещё раз в ближайшие прогоны.
UPDATE listing SET detail_at=NULL, detail_attempts=0
    WHERE json_extract(current, '$.title') GLOB '*[0-9]+[0-9] [Bb]ed*';
-- Метки из каталога Offer хранились как текст карточки, поэтому не исчезали вместе с меткой.
UPDATE OR IGNORE listing_fact SET origin='list' WHERE origin='text'
    AND listing_id IN (SELECT id FROM listing WHERE source='offer' AND detail_at IS NULL);
