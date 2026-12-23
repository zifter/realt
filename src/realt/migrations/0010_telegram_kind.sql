-- «2 этаж, новый дом 2026» читалось как дом. Забываем вид жилья и читаем группы заново: пустые поля дополнятся.
DELETE FROM listing_fact WHERE field='kind'
    AND listing_id IN (SELECT id FROM listing WHERE source LIKE 'tg\_%' ESCAPE '\');
UPDATE listing SET current=json_remove(current, '$.kind') WHERE source LIKE 'tg\_%' ESCAPE '\';
UPDATE source_state SET cursor=NULL WHERE source LIKE 'tg\_%' ESCAPE '\';
