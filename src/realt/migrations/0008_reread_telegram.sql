-- Первое чтение групп ошибалось в площади и виде жилья. Эти записи нигде не показывали: забываем и читаем заново.
DELETE FROM listing WHERE source LIKE 'tg\_%' ESCAPE '\';
UPDATE source_state SET cursor=NULL WHERE source LIKE 'tg\_%' ESCAPE '\';
