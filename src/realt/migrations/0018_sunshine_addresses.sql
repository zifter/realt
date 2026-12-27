-- Sunshine: адреса карточек были неверными. Номер с косой чертой обрезался («LESZV45/2» → «LESZV45»), а ссылку с пустым
-- городом («Apartment-in--ref…») сам сайт даёт, но не открывает. Карточка отвечала 404, и объявление каждое утро
-- «снималось», а вечером «возвращалось». Этих событий не было: убираем их и читаем карточки по верному адресу.
DELETE FROM event WHERE kind IN ('removed','returned') AND listing_id IN
    (SELECT id FROM listing WHERE source='sunshine' AND (url LIKE '%-in--ref%' OR key IN
        ('LESZV41','LESZV45','LESZV56','LESZV59','LESZV66','LEMAND1-6','LEMAND1-103')));
UPDATE listing SET status='active', status_reason=NULL, status_at=first_seen, missing_scans=0, next_check_at=NULL,
    detail_attempts=0,
    url=replace(url, '-in--ref',
        CASE json_extract(current, '$.district') WHEN 'paphos' THEN '-in-Paphos-ref' ELSE '-in-Limassol-ref' END)
WHERE source='sunshine' AND (url LIKE '%-in--ref%' OR key IN
    ('LESZV41','LESZV45','LESZV56','LESZV59','LESZV66','LEMAND1-6','LEMAND1-103'));
WITH number(cut, whole) AS (VALUES ('LESZV41','LESZV41/B'), ('LESZV45','LESZV45/2'), ('LESZV56','LESZV56/1'),
    ('LESZV59','LESZV59/2'), ('LESZV66','LESZV66/2'), ('LEMAND1-6','LEMAND1-6/101-102'), ('LEMAND1-103','LEMAND1-103/6'))
UPDATE listing SET key=number.whole, url=replace(url, '-ref'||number.cut||'/', '-ref'||number.whole||'/')
FROM number WHERE listing.source='sunshine' AND listing.key=number.cut;
-- Offer: снятое объявление выглядело ошибкой чтения, и проверку откладывали на срок до десяти дней. Спрашиваем сразу.
UPDATE listing SET next_check_at=NULL WHERE source='offer' AND status='missing';
