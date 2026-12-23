-- Разбор карточек научился новому: год и состояние из описания, этаж, веранда, номер агентства, улица и комплекс.
-- Только целевые цены: соседние перечитаются в свой срок. Дата в прошлом (ingest.REREAD), а не NULL: прочитанные факты остаются в силе, а новые карточки по-прежнему идут первыми.
UPDATE listing SET detail_at='2026-01-01T00:00:00+00:00', detail_attempts=0
WHERE status='active' AND detail_at IS NOT NULL AND source NOT LIKE 'tg\_%' ESCAPE '\'
    AND json_extract(current, '$.price_eur') BETWEEN 200000 AND 450000;
