package httpapi

import (
	"context"
	"errors"
	"net/http"
	"os"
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
		_, err := conn.Exec(ctx, "SET SESSION AUTHORIZATION medbill_api")
		return err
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
