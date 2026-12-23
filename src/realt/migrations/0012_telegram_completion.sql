-- «Завершение строительства — март 2027» не читалось. Группы читаем заново: пустые год и состояние дополнятся.
UPDATE source_state SET cursor=NULL WHERE source LIKE 'tg\_%' ESCAPE '\';
