-- The migration runner copies all pending model outcomes before dropping the old fields.
ALTER TABLE investigations
    DROP COLUMN review_checks,
    DROP COLUMN status,
    ADD CONSTRAINT investigation_save_metadata CHECK (
        (saved_at IS NULL AND summary IS NULL AND assessment IS NULL)
        OR (saved_at IS NOT NULL AND summary IS NOT NULL AND assessment IS NOT NULL)
    );
