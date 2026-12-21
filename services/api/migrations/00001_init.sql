-- +goose Up
-- The app schema is separate from public so that Supabase's automatic data API does not expose it.
CREATE SCHEMA app;

CREATE TABLE app.sessions (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash  bytea NOT NULL UNIQUE,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL
);
CREATE INDEX sessions_expires_at ON app.sessions (expires_at);

CREATE TABLE app.cases (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id      uuid NOT NULL REFERENCES app.sessions ON DELETE CASCADE,
    sample_id       text,
    title           text NOT NULL,
    status          text NOT NULL DEFAULT 'queued' CHECK (status IN
        ('queued', 'extracting', 'needs_review', 'checking', 'not_itemized', 'ready', 'disputing', 'failed', 'closed')),
    failure_reason  text,
    deadline        date,
    outcome         text CHECK (outcome IN ('corrected', 'partly_corrected', 'not_corrected', 'withdrawn', 'not_disputed')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX cases_by_session ON app.cases (session_id, created_at DESC, id DESC);

CREATE TABLE app.documents (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id         uuid NOT NULL REFERENCES app.cases ON DELETE CASCADE,
    kind            text NOT NULL CHECK (kind IN ('bill', 'eob')),
    storage_path    text NOT NULL,
    content_sha256  text NOT NULL,
    page_count      integer NOT NULL CHECK (page_count > 0),
    UNIQUE (case_id, kind)
);

-- data holds a Bill or Eob from contracts/openapi.yaml.
CREATE TABLE app.extractions (
    case_id           uuid NOT NULL REFERENCES app.cases ON DELETE CASCADE,
    kind              text NOT NULL CHECK (kind IN ('bill', 'eob')),
    data              jsonb NOT NULL,
    unclear_fields    jsonb NOT NULL DEFAULT '[]',
    pipeline_version  text NOT NULL,
    model_version     text NOT NULL,
    prompt_version    text NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (case_id, kind)
);

-- data holds an AuditResult from contracts/openapi.yaml.
CREATE TABLE app.audits (
    case_id        uuid PRIMARY KEY REFERENCES app.cases ON DELETE CASCADE,
    data           jsonb NOT NULL,
    rules_version  text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE app.letters (
    case_id       uuid PRIMARY KEY REFERENCES app.cases ON DELETE CASCADE,
    body          text NOT NULL,
    content_hash  text NOT NULL,
    updated_at    timestamptz NOT NULL DEFAULT now(),
    -- Without this, the body could change while the hash still matched an approval.
    CONSTRAINT letters_hash_matches_body CHECK (content_hash = encode(sha256(convert_to(body, 'UTF8')), 'hex'))
);

-- A letter is approved only while its content_hash matches this row.
CREATE TABLE app.approvals (
    case_id       uuid PRIMARY KEY REFERENCES app.cases ON DELETE CASCADE,
    content_hash  text NOT NULL,
    approved_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE app.jobs (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id           uuid NOT NULL REFERENCES app.cases ON DELETE CASCADE,
    kind              text NOT NULL CHECK (kind IN ('extract', 'check', 'answer', 'draft_letter')),
    payload           jsonb NOT NULL DEFAULT '{}',
    status            text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    attempts          integer NOT NULL DEFAULT 0,
    lease_expires_at  timestamptz,
    last_error        text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    CHECK ((status = 'running') = (lease_expires_at IS NOT NULL))
);
CREATE INDEX jobs_unfinished ON app.jobs (created_at) WHERE status IN ('queued', 'running');
CREATE INDEX jobs_by_case ON app.jobs (case_id);

-- job_id is set on answers only, so retrying a job cannot add a second answer.
-- role defaults to assistant because the AI service has no permission to set it.
CREATE TABLE app.messages (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id     uuid NOT NULL REFERENCES app.cases ON DELETE CASCADE,
    job_id      uuid UNIQUE REFERENCES app.jobs ON DELETE CASCADE,
    role        text NOT NULL DEFAULT 'assistant' CHECK (role IN ('user', 'assistant')),
    body        text NOT NULL,
    evidence    jsonb NOT NULL DEFAULT '[]',
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK ((role = 'assistant') = (job_id IS NOT NULL))
);
CREATE INDEX messages_by_case ON app.messages (case_id, created_at);

CREATE TABLE app.case_events (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id     uuid NOT NULL REFERENCES app.cases ON DELETE CASCADE,
    type        text NOT NULL CHECK (type IN ('status', 'step', 'tool', 'error')),
    message     text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX case_events_by_case ON app.case_events (case_id, id);

-- No foreign keys: audit records outlive the case. Never store document text here.
CREATE TABLE app.audit_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id  uuid,
    case_id     uuid,
    action      text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_log_created_at ON app.audit_log (created_at);

-- The Python service's permissions. The deployment creates a login user that is a member of this role.
-- +goose StatementBegin
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'medbill_ai') THEN
        CREATE ROLE medbill_ai NOLOGIN;
    END IF;
END
$$;
-- +goose StatementEnd
GRANT USAGE ON SCHEMA app TO medbill_ai;
GRANT SELECT ON app.cases, app.documents, app.jobs TO medbill_ai;
GRANT UPDATE (status, failure_reason, updated_at) ON app.cases TO medbill_ai;
GRANT UPDATE (status, attempts, lease_expires_at, last_error, updated_at) ON app.jobs TO medbill_ai;
GRANT SELECT, INSERT, UPDATE ON app.extractions, app.audits, app.letters TO medbill_ai;
GRANT SELECT ON app.messages TO medbill_ai;
GRANT INSERT (case_id, job_id, body, evidence) ON app.messages TO medbill_ai;
GRANT SELECT, INSERT ON app.case_events TO medbill_ai;

-- +goose Down
DROP SCHEMA app CASCADE;
