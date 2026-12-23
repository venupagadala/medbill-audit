-- The logins the two hosted services use. The owner runs this after the migrations,
-- again after any migration that adds a table, and then sets each password with
-- psql's \password, so that no password is ever in a file or a command line.
-- Run it in one transaction (psql --single-transaction). See docs/RUNBOOK.md.
--
-- Running it again takes away what was added to either login since. It stops,
-- naming the login, at what it cannot remove: a role attribute, an owned object
-- or a membership that someone else granted.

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

-- Start from nothing: only the memberships and rights below are wanted.
DO $$
DECLARE
    extra record;
BEGIN
    FOR extra IN
        SELECT granted.rolname AS role, login.rolname AS login
        FROM pg_auth_members
        JOIN pg_roles granted ON granted.oid = roleid
        JOIN pg_roles login ON login.oid = member
        WHERE login.rolname = 'medbill_api'
            OR (login.rolname = 'medbill_ai_service' AND granted.rolname <> 'medbill_ai')
    LOOP
        EXECUTE format('REVOKE %I FROM %I', extra.role, extra.login);
    END LOOP;
    IF NOT pg_has_role('medbill_ai_service', 'medbill_ai', 'MEMBER') THEN
        GRANT medbill_ai TO medbill_ai_service;
    END IF;
END
$$;
REVOKE ALL ON ALL TABLES IN SCHEMA app FROM medbill_api, medbill_ai_service;
REVOKE ALL ON SCHEMA app FROM medbill_api, medbill_ai_service;

-- What the API does, and no more. UPDATE on a table is also what a row lock needs.
GRANT USAGE ON SCHEMA app TO medbill_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON app.sessions, app.cases TO medbill_api;
GRANT SELECT, INSERT ON app.documents, app.extractions, app.audits, app.case_events TO medbill_api;
GRANT SELECT, INSERT, UPDATE ON app.jobs TO medbill_api;
GRANT SELECT, INSERT, DELETE ON app.audit_log TO medbill_api;
-- Lets the sweep lock the old records it deletes. The column is generated, so it
-- cannot be given a value of the caller's choosing.
GRANT UPDATE (id) ON app.audit_log TO medbill_api;

DO $$
DECLARE
    login record;
    wanted text[];
    held text[];
BEGIN
    FOR login IN SELECT * FROM pg_roles WHERE rolname IN ('medbill_api', 'medbill_ai_service') LOOP
        IF login.rolsuper OR login.rolcreaterole OR login.rolcreatedb
                OR login.rolreplication OR login.rolbypassrls THEN
            RAISE EXCEPTION '% has a role attribute that it must not have', login.rolname;
        END IF;
        IF EXISTS (SELECT FROM pg_class WHERE relowner = login.oid)
                OR EXISTS (SELECT FROM pg_namespace WHERE nspowner = login.oid) THEN
            RAISE EXCEPTION '% owns a table or a schema', login.rolname;
        END IF;
        wanted := CASE login.rolname WHEN 'medbill_api' THEN '{}' ELSE '{medbill_ai}' END;
        SELECT coalesce(array_agg(rolname::text), '{}') INTO held FROM pg_roles
            WHERE rolname <> login.rolname AND pg_has_role(login.rolname, oid, 'MEMBER');
        IF held <> wanted THEN
            RAISE EXCEPTION '% must be a member of % only, not of %', login.rolname, wanted, held;
        END IF;
    END LOOP;
END
$$;
