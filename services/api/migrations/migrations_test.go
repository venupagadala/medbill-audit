package migrations_test

import (
	"context"
	"errors"
	"os"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

const insufficientPrivilege = "42501"

// The AI service must never be able to approve a letter or change the audit log.
func TestAIRolePermissions(t *testing.T) {
	url := os.Getenv("DATABASE_URL")
	if url == "" {
		t.Skip("DATABASE_URL is not set; run make verify")
	}
	ctx := context.Background()
	conn, err := pgx.Connect(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = conn.Close(ctx) })

	tests := []struct {
		name    string
		sql     string
		allowed bool
	}{
		{"add an event", `INSERT INTO app.case_events (case_id, type, message) SELECT id, 'step', 'test' FROM app.cases`, true},
		{"update case status", `UPDATE app.cases SET status = 'extracting' WHERE false`, true},
		{"move a case to another session", `UPDATE app.cases SET session_id = gen_random_uuid() WHERE false`, false},
		{"read sessions", `SELECT * FROM app.sessions`, false},
		{"approve a letter", `INSERT INTO app.approvals (case_id, content_hash) VALUES (gen_random_uuid(), 'x')`, false},
		{"write the audit log", `INSERT INTO app.audit_log (action) VALUES ('x')`, false},
		{"delete a case", `DELETE FROM app.cases WHERE false`, false},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			tx, err := conn.Begin(ctx)
			if err != nil {
				t.Fatal(err)
			}
			defer func() { _ = tx.Rollback(ctx) }()
			if _, err := tx.Exec(ctx, `SET LOCAL ROLE medbill_ai`); err != nil {
				t.Fatal(err)
			}
			_, err = tx.Exec(ctx, tt.sql)
			var pgErr *pgconn.PgError
			switch {
			case tt.allowed && err != nil:
				t.Fatalf("want allowed, got %v", err)
			case !tt.allowed && (!errors.As(err, &pgErr) || pgErr.Code != insufficientPrivilege):
				t.Fatalf("want permission denied, got %v", err)
			}
		})
	}
}
