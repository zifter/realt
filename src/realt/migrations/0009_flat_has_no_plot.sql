-- Карточка не всегда называет вид жилья, и «участок» квартиры возвращался. Убираем ещё раз, причина исправлена.
DELETE FROM listing_fact WHERE field='plot_m2'
    AND listing_id IN (SELECT id FROM listing WHERE json_extract(current, '$.kind')='apartment');
UPDATE listing SET current=json_remove(current, '$.plot_m2') WHERE json_extract(current, '$.kind')='apartment';
