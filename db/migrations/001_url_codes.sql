BEGIN;

CREATE TABLE IF NOT EXISTS urls (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    clicks INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW()
);

-- The API encodes sequence values in Base62 while continuing to serve legacy IDs.
CREATE SEQUENCE IF NOT EXISTS url_code_id_seq AS BIGINT;
ALTER TABLE urls ADD COLUMN IF NOT EXISTS url_key BYTEA;

-- Preserve every legacy mapping. Only one row per exact URL needs a lookup key.
-- Reapplying this migration leaves an existing canonical mapping in place.
WITH canonical AS (
    SELECT DISTINCT ON (url COLLATE "C") id, url
    FROM urls
    ORDER BY url COLLATE "C", (url_key IS NOT NULL) DESC, created_at NULLS LAST, id
)
UPDATE urls AS target
SET url_key = sha256(convert_to(canonical.url, 'UTF8'))
FROM canonical
WHERE target.id = canonical.id AND target.url_key IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS urls_url_key_unique ON urls (url_key);
COMMIT;
