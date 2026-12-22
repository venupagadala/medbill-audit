package migrations_test

import (
	"context"
	"errors"
	"os"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

const (
	insufficientPrivilege = "42501"
	checkViolation        = "23514"
)

func connect(t *testing.T) *pgx.Conn {
	t.Helper()
	url := os.Getenv("DATABASE_URL")
	if url == "" {
		t.Fatal("DATABASE_URL is not set; run make verify-api")
	}
	conn, err := pgx.Connect(context.Background(), url)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = conn.Close(context.Background()) })
	return conn
}

// The AI service must never be able to approve a letter or change the audit log.
func TestAIRolePermissions(t *testing.T) {
	ctx := context.Background()
	conn := connect(t)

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
		{"change the audit log", `UPDATE app.audit_log SET action = 'x' WHERE false`, false},
		{"erase the audit log", `DELETE FROM app.audit_log WHERE false`, false},
		{"write a message as the user", `INSERT INTO app.messages (case_id, role, body) VALUES (gen_random_uuid(), 'user', 'x')`, false},
		{"count a model call", `INSERT INTO app.model_calls (day, calls) VALUES ('2000-01-01', 1)`, true},
		{"erase the count of model calls", `DELETE FROM app.model_calls WHERE false`, false},
		{"create a job", `INSERT INTO app.jobs (case_id, kind) VALUES (gen_random_uuid(), 'extract')`, false},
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

// An approval stores the hash of the text the user saw, so the stored hash must always describe the stored text.
func TestLetterTextCannotChangeWithoutItsHash(t *testing.T) {
	ctx := context.Background()
	tx, err := connect(t).Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	_, err = tx.Exec(ctx, `
		WITH s AS (INSERT INTO app.sessions (token_hash, expires_at) VALUES ('test', now()) RETURNING id),
		     c AS (INSERT INTO app.cases (session_id, title) SELECT id, 'test' FROM s RETURNING id)
		INSERT INTO app.letters (case_id, body, content_hash)
		SELECT id, 'Olá', encode(sha256(convert_to('Olá', 'UTF8')), 'hex') FROM c`)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `SET LOCAL ROLE medbill_ai`); err != nil {
		t.Fatal(err)
	}
	_, err = tx.Exec(ctx, `UPDATE app.letters SET body = 'changed'`)
	var pgErr *pgconn.PgError
	if !errors.As(err, &pgErr) || pgErr.Code != checkViolation {
		t.Fatalf("want a check violation, got %v", err)
	}
}
