-- У Offer пропускали НДС у цены и площадь участка: прочитанные карточки откроем ещё раз.
UPDATE listing SET detail_at=NULL, detail_attempts=0 WHERE source='offer' AND detail_at IS NOT NULL;
-- «Plot» у квартиры — её общая площадь с верандами, а не участок.
DELETE FROM listing_fact WHERE field='plot_m2'
    AND listing_id IN (SELECT id FROM listing WHERE json_extract(current, '$.kind')='apartment');
UPDATE listing SET current=json_remove(current, '$.plot_m2') WHERE json_extract(current, '$.kind')='apartment';
-- Условные запросы не понадобились: источники не отдают ETag и Last-Modified.
DROP TABLE IF EXISTS http_validator;
