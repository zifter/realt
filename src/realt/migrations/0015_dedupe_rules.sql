-- Номер правила склейки, по которому собраны объекты. Код с новым правилом один раз проверит прежние склейки.
CREATE TABLE IF NOT EXISTS dedupe_rules (version INTEGER NOT NULL);
INSERT INTO dedupe_rules SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM dedupe_rules);
