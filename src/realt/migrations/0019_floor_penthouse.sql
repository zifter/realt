-- «Floor: Penthouse» вместо номера этажа: это поле мы пропускали. Перечитываем (ingest.REREAD) квартиры Cyprus Domus без этажа
-- и карточки соседних сайтов, где этаж известен только из описания: рядом с пентхаусом там встречается «first floor».
-- Прежние факты остаются в силе, лимит карточек на прогон прежний.
UPDATE listing SET detail_at='2026-01-01T00:00:00+00:00', detail_attempts=0
WHERE status='active' AND detail_at IS NOT NULL AND json_extract(current, '$.kind')='apartment'
    AND COALESCE(json_extract(current, '$.subtype'), '')<>'penthouse'
    AND (source='domus' AND json_extract(current, '$.floor') IS NULL
        OR source IN ('cyprusproperties','fox','vivo') AND json_extract(current, '$.floor') IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM listing_fact f
            WHERE f.listing_id=listing.id AND f.field='floor' AND f.origin<>'text'));
