-- У Option площадь записывалась вместе с крытой верандой. Забываем прежние значения и перечитываем карточки.
DELETE FROM listing_fact WHERE field='covered_m2' AND listing_id IN (SELECT id FROM listing WHERE source='option');
UPDATE listing SET detail_at=NULL, current=json_remove(current, '$.covered_m2') WHERE source='option';
