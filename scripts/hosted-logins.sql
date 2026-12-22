-- The logins the two hosted services use. The owner runs this after the migrations,
-- again after any migration that adds a table, and then sets each password with
-- psql's \password, so that no password is ever in a file or a command line.
-- See docs/RUNBOOK.md.

-- The DO blocks let the script run more than once.
DO $$
BEGIN
    CREATE ROLE medbill_api LOGIN;
EXCEPTION
    WHEN duplicate_object OR unique_violation THEN NULL;
END
$$;
DO $$
BEGIN
    CREATE ROLE medbill_ai_service LOGIN IN ROLE medbill_ai;
EXCEPTION
    WHEN duplicate_object OR unique_violation THEN NULL;
END
$$;

-- What the API does, and no more. UPDATE on a table is also what a row lock needs.
GRANT USAGE ON SCHEMA app TO medbill_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON app.sessions, app.cases TO medbill_api;
GRANT SELECT, INSERT ON app.documents, app.extractions, app.audits, app.case_events TO medbill_api;
GRANT SELECT, INSERT, UPDATE ON app.jobs TO medbill_api;
GRANT SELECT, INSERT, DELETE ON app.audit_log TO medbill_api;
-- Lets the sweep lock the old records it deletes. The column is generated, so it
-- cannot be given a value of the caller's choosing.
GRANT UPDATE (id) ON app.audit_log TO medbill_api;
