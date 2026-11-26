CREATE EXTENSION IF NOT EXISTS fuzzystrmatch;
ALTER TABLE messages ADD COLUMN IF NOT EXISTS related_reports jsonb NOT NULL DEFAULT '[]';
ALTER TABLE messages ADD COLUMN IF NOT EXISTS review_checks jsonb NOT NULL DEFAULT '{}';

ALTER TABLE case_spam ADD COLUMN IF NOT EXISTS normalized_text text;
ALTER TABLE case_spam ADD COLUMN IF NOT EXISTS normalized_length integer
    GENERATED ALWAYS AS (char_length(normalized_text)) STORED;
CREATE INDEX IF NOT EXISTS case_spam_length ON case_spam (normalized_length)
    WHERE normalized_length IS NOT NULL;
CREATE INDEX IF NOT EXISTS case_phishing_flagged_host ON case_phishing (hostname, investigation_id)
    WHERE result->>'status' = 'ok' AND result #>> '{prediction,decision}' IN ('warn','block');
