-- +goose Up
-- The API counts a session's recent changes before accepting another.
CREATE INDEX audit_log_by_session ON app.audit_log (session_id, created_at);

-- +goose Down
DROP INDEX app.audit_log_by_session;
