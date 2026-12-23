-- Разбор карточек научился новому: год и состояние из описания, этаж, веранда, номер агентства, улица и комплекс.
-- Дата в прошлом, а не NULL: прочитанные факты остаются в силе, а новые карточки по-прежнему идут первыми.
UPDATE listing SET detail_at='2026-01-01T00:00:00+00:00', detail_attempts=0
WHERE status='active' AND detail_at IS NOT NULL AND source NOT LIKE 'tg\_%' ESCAPE '\';
