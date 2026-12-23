-- Сообщения без площади — шаблоны: разные квартиры комплекса попали в одно объявление с ложной историей цены.
-- Забываем их и читаем группы заново, теперь цена входит в ключ. Остальные объявления не меняются.
DELETE FROM listing WHERE source LIKE 'tg\_%' ESCAPE '\'
    AND json_extract(current, '$.covered_m2') IS NULL AND json_extract(current, '$.plot_m2') IS NULL;
UPDATE source_state SET cursor=NULL WHERE source LIKE 'tg\_%' ESCAPE '\';
