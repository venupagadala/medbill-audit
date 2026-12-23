package httpapi

import (
	"context"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"
)

// ErrLogin says that the database login may do more than this service should. It
// is made by scripts/hosted-logins.sql.
var ErrLogin = errors.New("DATABASE_URL must use the limited login from scripts/hosted-logins.sql")

// The same rights as that script grants, on the tables in schema app.
const intendedRights = `{
	"sessions": ["SELECT", "INSERT", "UPDATE", "DELETE"],
	"cases": ["SELECT", "INSERT", "UPDATE", "DELETE"],
	"documents": ["SELECT", "INSERT"],
	"extractions": ["SELECT", "INSERT"],
	"audits": ["SELECT", "INSERT"],
	"case_events": ["SELECT", "INSERT"],
	"jobs": ["SELECT", "INSERT", "UPDATE"],
	"audit_log": ["SELECT", "INSERT", "UPDATE", "DELETE"]
}`

// True when the login has a role attribute or a membership, can create in the
// schema, or holds any right that is not intended. A superuser counts as a member
// of every role, and an owner has every right on what it owns.
const mayDoTooMuch = `SELECT
	(SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls
		FROM pg_roles WHERE rolname = session_user)
	OR EXISTS (SELECT FROM pg_roles
		WHERE rolname <> session_user AND pg_has_role(session_user, oid, 'MEMBER'))
	OR has_schema_privilege('app', 'CREATE')
	OR EXISTS (SELECT FROM pg_class c,
			unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']) AS p
		WHERE c.relnamespace = 'app'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
			AND CASE WHEN p IN ('DELETE', 'TRUNCATE', 'TRIGGER') THEN has_table_privilege(c.oid, p)
				ELSE has_any_column_privilege(c.oid, p) END
			AND NOT coalesce($1::jsonb -> c.relname ? p, false))
	-- UPDATE on the audit log is for locking rows, so only its generated column.
	OR EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'app.audit_log'::regclass
		AND attnum > 0 AND NOT attisdropped AND attname <> 'id'
		AND has_column_privilege(attrelid, attnum, 'UPDATE'))`

// CheckLogin returns ErrLogin when the connection's login may do too much.
func CheckLogin(ctx context.Context, db interface {
	QueryRow(context.Context, string, ...any) pgx.Row
}) error {
	var tooMuch bool
	if err := db.QueryRow(ctx, mayDoTooMuch, intendedRights).Scan(&tooMuch); err != nil {
		return fmt.Errorf("check the database login: %w", err)
	}
	if tooMuch {
		return ErrLogin
	}
	return nil
}
