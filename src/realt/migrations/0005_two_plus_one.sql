-- «2+1 Bed» читалось как одна спальня. Забываем неверное значение, чтобы исправление не выглядело изменением объявления.
DELETE FROM listing_fact WHERE field='bedrooms' AND listing_id IN
    (SELECT id FROM listing WHERE json_extract(current, '$.title') GLOB '*[0-9]+[0-9] [Bb]ed*');
UPDATE listing SET current=json_remove(current, '$.bedrooms')
    WHERE json_extract(current, '$.title') GLOB '*[0-9]+[0-9] [Bb]ed*';
