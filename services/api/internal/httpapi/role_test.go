package httpapi

import (
	"context"
	"errors"
	"net/http"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

// limitedPool connects as the hosted API does, after the owner has run the script
// that makes its login.
func limitedPool(t *testing.T, a *testAPI) *pgxpool.Pool {
	t.Helper()
	script, err := os.ReadFile("../../../../scripts/hosted-logins.sql")
	if err != nil {
		t.Fatal(err)
	}
	// Twice: the owner runs it again after a migration.
	a.exec(string(script))
	a.exec(string(script))

	config := a.db.Config()
	config.AfterConnect = func(ctx context.Context, conn *pgx.Conn) error {
		if _, err := conn.Exec(ctx, "SET SESSION AUTHORIZATION medbill_api"); err != nil {
			return err
		}
		return CheckLogin(ctx, conn)
	}
	pool, err := pgxpool.NewWithConfig(context.Background(), config)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	return pool
}

// Every query the API makes works with its own login, and not only as the owner.
func TestTheAPIsOwnLoginCanDoItsWork(t *testing.T) {
	a := newAPI(t)
	a.config.DB = limitedPool(t, a)
	a.config.Sessions = SessionLimits{PerVisitorHourly: 10, TotalDaily: 10}
	a.handler = New(a.config)

	token := a.session()
	queued := a.createCase(token)
	a.config.Samples[0].results = a.results
	finished := a.createCase(token)
	a.expect(http.StatusOK, "GET", "/v1/cases", token, "", nil)
	a.expect(http.StatusOK, "GET", finished, token, "", nil)
	a.expect(http.StatusOK, "GET", finished+"/events", token, "", nil)
	a.expect(http.StatusOK, "GET", finished+"/documents/bill", token, "", nil)
	a.expect(http.StatusOK, "PATCH", finished, token, `{"status":"disputing"}`, nil)
	a.expect(http.StatusConflict, "PATCH", queued, token, `{"status":"disputing"}`, nil)
	a.exec(`UPDATE app.cases SET status = 'failed' WHERE status = 'queued'`)
	a.expect(http.StatusAccepted, "POST", queued+"/retry", token, "", nil)
	a.expect(http.StatusNoContent, "DELETE", finished, token, "", nil)

	// Something for every part of the sweep.
	a.session()
	a.exec(`UPDATE app.sessions SET expires_at = now() WHERE id NOT IN (SELECT session_id FROM app.cases)`)
	a.exec(`UPDATE app.audit_log SET created_at = now() - interval '40 days' WHERE action = 'case.deleted'`)
	a.exec(`UPDATE app.jobs SET status = 'running', attempts = 1, lease_expires_at = now() - interval '1 minute'`)
	a.exec(`INSERT INTO app.jobs (case_id, kind, status, attempts) SELECT id, 'answer', 'queued', 3 FROM app.cases LIMIT 1`)
	var swept sweepResult
	a.expect(http.StatusOK, "POST", "/internal/sweep", sweepSecret, "", &swept)
	if swept.Failed != 1 || swept.Requeued == 0 || swept.DeletedSessions != 1 || swept.DeletedAuditRecords != 1 {
		t.Fatalf("got %+v", swept)
	}
	a.exec(`UPDATE app.sessions SET expires_at = now()`)
	a.expect(http.StatusOK, "POST", "/internal/sweep", sweepSecret, "", &swept)
	var session contract.Session
	a.expect(http.StatusCreated, "POST", "/v1/sessions", "", "", &session)
}

func TestTheAPIsOwnLoginCannotDoMore(t *testing.T) {
	a := newAPI(t)
	pool := limitedPool(t, a)
	for name, sql := range map[string]string{
		"approve a letter":      `INSERT INTO app.approvals (case_id, content_hash) VALUES (gen_random_uuid(), 'x')`,
		"rewrite the audit log": `UPDATE app.audit_log SET action = 'x' WHERE false`,
		"change findings":       `UPDATE app.audits SET data = '{}' WHERE false`,
		"reset the model calls": `DELETE FROM app.model_calls`,
		"add a table":           `CREATE TABLE app.extra (id int)`,
		"drop a table":          `DROP TABLE app.cases`,
		"act as the AI service": `SET ROLE medbill_ai`,
		"make a login":          `CREATE ROLE another LOGIN`,
	} {
		_, err := pool.Exec(context.Background(), sql)
		var pgErr *pgconn.PgError
		if !errors.As(err, &pgErr) || pgErr.Code != "42501" {
			t.Errorf("%s: want permission denied, got %v", name, err)
		}
	}
}

// asLogin runs the setup as the owner, then checks the login the way a new
// connection does. Everything is rolled back, so other tests see none of it.
func asLogin(t *testing.T, a *testAPI, login string, setup ...string) error {
	t.Helper()
	ctx := context.Background()
	tx, err := a.db.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	for _, sql := range append(setup, "SET LOCAL SESSION AUTHORIZATION "+login) {
		if _, err := tx.Exec(ctx, sql); err != nil {
			t.Fatalf("%s: %v", sql, err)
		}
	}
	return CheckLogin(ctx, tx)
}

func script(t *testing.T) string {
	t.Helper()
	sql, err := os.ReadFile("../../../../scripts/hosted-logins.sql")
	if err != nil {
		t.Fatal(err)
	}
	return string(sql)
}

func TestTheAPIRefusesALoginThatMayDoMore(t *testing.T) {
	a := newAPI(t)
	a.exec(script(t))
	if err := asLogin(t, a, "medbill_api"); err != nil {
		t.Fatalf("the login the script makes: %v", err)
	}
	if err := asLogin(t, a, "postgres"); !errors.Is(err, ErrLogin) {
		t.Fatalf("a superuser: got %v", err)
	}
	for name, grant := range map[string]string{
		"a member of another role":    `GRANT pg_monitor TO medbill_api`,
		"a member of the AI's role":   `GRANT medbill_ai TO medbill_api`,
		"may create logins":           `ALTER ROLE medbill_api CREATEROLE`,
		"may create databases":        `ALTER ROLE medbill_api CREATEDB`,
		"owns a table":                `ALTER TABLE app.letters OWNER TO medbill_api`,
		"may add tables":              `GRANT CREATE ON SCHEMA app TO medbill_api`,
		"may approve a letter":        `GRANT INSERT ON app.approvals TO medbill_api`,
		"may change findings":         `GRANT UPDATE (data) ON app.audits TO medbill_api`,
		"may rewrite the audit log":   `GRANT UPDATE (action) ON app.audit_log TO medbill_api`,
		"may empty the sessions":      `GRANT TRUNCATE ON app.sessions TO medbill_api`,
		"may reset the model calls":   `GRANT DELETE ON app.model_calls TO medbill_api`,
		"may do what PUBLIC is given": `GRANT DELETE ON app.documents TO PUBLIC`,
	} {
		if err := asLogin(t, a, "medbill_api", grant); !errors.Is(err, ErrLogin) {
			t.Errorf("%s: got %v", name, err)
		}
	}
}

func TestRunningTheScriptAgainRemovesWhatWasAdded(t *testing.T) {
	a := newAPI(t)
	a.exec(script(t))
	added := []string{
		`GRANT pg_monitor, medbill_ai TO medbill_api`,
		`GRANT INSERT ON app.approvals TO medbill_api`,
		`GRANT UPDATE (action) ON app.audit_log TO medbill_api`,
		`GRANT CREATE ON SCHEMA app TO medbill_api`,
	}
	if err := asLogin(t, a, "medbill_api", append(added, script(t))...); err != nil {
		t.Fatal(err)
	}
}

// What the script cannot safely remove, it names and stops at.
func TestTheScriptStopsAtWhatItCannotRemove(t *testing.T) {
	a := newAPI(t)
	a.exec(script(t))
	ctx := context.Background()
	for _, added := range []string{
		`ALTER ROLE medbill_api CREATEDB`,
		`ALTER TABLE app.letters OWNER TO medbill_ai_service`,
	} {
		tx, err := a.db.Begin(ctx)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := tx.Exec(ctx, added); err != nil {
			t.Fatal(err)
		}
		_, err = tx.Exec(ctx, script(t))
		if err == nil || !strings.Contains(err.Error(), "medbill_") {
			t.Errorf("%s: got %v", added, err)
		}
		_ = tx.Rollback(ctx)
	}
}
