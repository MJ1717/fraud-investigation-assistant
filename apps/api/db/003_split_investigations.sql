-- The runner applies this migration in one transaction, once per workspace.
LOCK TABLE runs, messages, case_spam, case_phishing IN ACCESS EXCLUSIVE MODE;

CREATE TABLE investigations (
    id uuid PRIMARY KEY,
    source_message_id bigint NOT NULL UNIQUE REFERENCES messages(id),
    check_spam boolean NOT NULL,
    accepted_urls text[] NOT NULL,
    review_checks jsonb NOT NULL DEFAULT '{}',
    related_reports jsonb NOT NULL DEFAULT '[]',
    source_type text NOT NULL DEFAULT 'user' CHECK (source_type IN ('user', 'demo')),
    summary text,
    assessment text,
    status text CHECK (status = 'needs_review'),
    saved_at timestamptz,
    CHECK (check_spam OR cardinality(accepted_urls) > 0),
    CHECK ((saved_at IS NULL AND summary IS NULL AND assessment IS NULL AND status IS NULL)
        OR (saved_at IS NOT NULL AND summary IS NOT NULL AND assessment IS NOT NULL AND status IS NOT NULL))
);

INSERT INTO investigations (id, source_message_id, check_spam, accepted_urls, review_checks,
                           related_reports, source_type, summary, assessment, status, saved_at)
SELECT investigation_id, id, check_spam, accepted_urls, review_checks,
       related_reports, source_type, summary, assessment, status, saved_at
FROM messages WHERE investigation_id IS NOT NULL;

ALTER TABLE runs ADD FOREIGN KEY (current_investigation_id) REFERENCES investigations(id);
ALTER TABLE case_spam
    ADD FOREIGN KEY (investigation_id) REFERENCES investigations(id),
    DROP COLUMN source_message_id;
ALTER TABLE case_phishing
    ADD FOREIGN KEY (investigation_id) REFERENCES investigations(id),
    DROP COLUMN source_message_id;

ALTER TABLE messages
    DROP COLUMN investigation_id, DROP COLUMN check_spam, DROP COLUMN accepted_urls,
    DROP COLUMN review_checks, DROP COLUMN related_reports, DROP COLUMN source_type,
    DROP COLUMN summary, DROP COLUMN assessment, DROP COLUMN status, DROP COLUMN saved_at;

CREATE INDEX investigations_saved_order ON investigations (saved_at DESC, source_message_id DESC)
    WHERE saved_at IS NOT NULL;

-- Keep the original user-role constraint across the new table boundary.
CREATE FUNCTION check_investigation_source() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM messages WHERE id = NEW.source_message_id AND role = 'user' FOR SHARE) THEN
        RAISE EXCEPTION 'An investigation requires a user message' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER check_investigation_source BEFORE INSERT OR UPDATE OF source_message_id ON investigations
    FOR EACH ROW EXECUTE FUNCTION check_investigation_source();

CREATE FUNCTION check_message_role_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM investigations WHERE source_message_id = NEW.id) THEN
        RAISE EXCEPTION 'An investigation requires a user message' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER check_message_role_change BEFORE UPDATE OF role ON messages
    FOR EACH ROW WHEN (NEW.role <> 'user' AND NEW.role <> OLD.role)
    EXECUTE FUNCTION check_message_role_change();
