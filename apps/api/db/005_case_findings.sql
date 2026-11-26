ALTER TABLE investigations ADD COLUMN spam_text text;
UPDATE investigations i SET spam_text = m.text FROM messages m
WHERE i.check_spam AND m.id = i.source_message_id;

ALTER TABLE investigations
    DROP CONSTRAINT investigation_save_metadata,
    DROP COLUMN summary,
    ADD CHECK (check_spam = (spam_text IS NOT NULL)),
    ADD CHECK ((saved_at IS NULL) = (assessment IS NULL));

-- Preserve historical lookup order and findings, including matches to older cases.
UPDATE investigations i SET related_reports = (
    SELECT jsonb_agg(CASE WHEN jsonb_typeof(report #> '{result,matches}') = 'array'
        THEN jsonb_set(report, '{result,matches}', COALESCE((
            SELECT jsonb_agg(m - 'summary' ORDER BY pos)
            FROM jsonb_array_elements(report #> '{result,matches}') WITH ORDINALITY AS matches(m, pos)
        ), '[]'::jsonb))
        ELSE report END ORDER BY seq)
    FROM jsonb_array_elements(i.related_reports) WITH ORDINALITY AS reports(report, seq)
) WHERE jsonb_path_exists(related_reports, '$[*].result.matches[*].summary');

CREATE VIEW saved_case_previews AS
SELECT i.id AS case_id, i.assessment, i.source_type, i.saved_at AS created_at, i.source_message_id,
       CASE WHEN i.check_spam THEN left(i.spam_text, 90) || ' · ' ||
                coalesce(s.result #>> '{prediction,label}', s.result->>'status')
            ELSE p.hostname || ' · ' || coalesce(p.result #>> '{prediction,decision}', p.result->>'status')
       END AS preview
FROM investigations i
LEFT JOIN case_spam s ON s.investigation_id = i.id
LEFT JOIN case_phishing p ON p.investigation_id = i.id AND p.link_position = 0
WHERE i.saved_at IS NOT NULL;
