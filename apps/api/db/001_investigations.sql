-- Apply as one transaction before using the storage functions.
CREATE TABLE IF NOT EXISTS runs (
    id uuid PRIMARY KEY,
    opening_request_id text UNIQUE,
    current_investigation_id uuid,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE IF NOT EXISTS messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id),
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    text text NOT NULL,
    client_request_id text NOT NULL,
    tool_results jsonb NOT NULL DEFAULT '[]',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    investigation_id uuid UNIQUE,
    check_spam boolean NOT NULL,
    accepted_urls text[] NOT NULL,
    summary text,
    assessment text,
    status text CHECK (status = 'needs_review'),
    saved_at timestamptz,
    UNIQUE (run_id, role, client_request_id),
    UNIQUE (investigation_id, id),
    CHECK ((investigation_id IS NOT NULL) = (check_spam OR cardinality(accepted_urls) > 0)),
    CHECK (investigation_id IS NULL OR role = 'user'),
    CHECK ((saved_at IS NULL AND summary IS NULL AND assessment IS NULL AND status IS NULL)
        OR (saved_at IS NOT NULL AND investigation_id IS NOT NULL AND summary IS NOT NULL
            AND assessment IS NOT NULL AND status IS NOT NULL))
);

-- Existing shared workspaces contain user submissions. Demo saves opt in explicitly.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS source_type text NOT NULL DEFAULT 'user'
    CHECK (source_type IN ('user', 'demo'));
CREATE INDEX IF NOT EXISTS messages_saved_order ON messages (saved_at DESC, id DESC)
    WHERE saved_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS case_spam (
    investigation_id uuid PRIMARY KEY,
    source_message_id bigint NOT NULL,
    result jsonb NOT NULL,
    FOREIGN KEY (investigation_id, source_message_id) REFERENCES messages(investigation_id, id)
);

CREATE TABLE IF NOT EXISTS case_phishing (
    investigation_id uuid NOT NULL,
    link_position integer NOT NULL CHECK (link_position >= 0),
    source_message_id bigint NOT NULL,
    url text NOT NULL,
    hostname text NOT NULL,
    result jsonb NOT NULL,
    PRIMARY KEY (investigation_id, link_position),
    FOREIGN KEY (investigation_id, source_message_id) REFERENCES messages(investigation_id, id)
);
