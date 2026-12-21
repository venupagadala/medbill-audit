package httpapi

import (
	"context"
	"crypto/subtle"
	"net/http"

	"github.com/jackc/pgx/v5"
)

const (
	maxJobAttempts     = 3
	auditRetentionDays = 30
	failureReason      = "Processing failed after several attempts."
)

type sweepResult struct {
	Requeued            int64 `json:"requeued"`
	Failed              int64 `json:"failed"`
	DeletedSessions     int64 `json:"deletedSessions"`
	DeletedAuditRecords int64 `json:"deletedAuditRecords"`
}

// sweep is called by a scheduler, not by users, so it has its own secret.
func (s *Server) sweep(w http.ResponseWriter, r *http.Request) {
	token, ok := bearerToken(r)
	// Comparing hashes keeps the time independent of the secret's length too.
	if !ok || subtle.ConstantTimeCompare(hashToken(token), hashToken(s.SweepSecret)) != 1 {
		writeUnauthorized(w)
		return
	}
	result, waiting, err := s.cleanUp(r.Context())
	if err != nil {
		s.fail(w, "sweep", err)
		return
	}
	if waiting {
		s.Waker.Wake()
	}
	writeJSON(w, http.StatusOK, result)
}

// cleanUp is safe to run twice at once: each statement changes only rows that
// still match its condition after any lock on them is released.
//
// attempts counts how often the worker has claimed a job.
func (s *Server) cleanUp(ctx context.Context) (result sweepResult, waiting bool, err error) {
	err = pgx.BeginFunc(ctx, s.DB, func(tx pgx.Tx) error {
		// A case only fails from the states that are still being processed.
		err := tx.QueryRow(ctx, `WITH failed AS (
				UPDATE app.jobs SET status = 'failed', lease_expires_at = NULL,
					last_error = 'attempts exhausted', updated_at = now()
				WHERE attempts >= $1 AND (status = 'queued' OR (status = 'running' AND lease_expires_at < now()))
				RETURNING case_id
			), stopped AS (
				UPDATE app.cases SET status = 'failed', failure_reason = $2, updated_at = now()
				WHERE id IN (SELECT case_id FROM failed) AND status IN ('queued', 'extracting', 'checking')
				RETURNING id, session_id
			), logged AS (
				INSERT INTO app.audit_log (session_id, case_id, action) SELECT session_id, id, 'case.failed' FROM stopped
			)
			SELECT count(*) FROM failed`, maxJobAttempts, failureReason).Scan(&result.Failed)
		if err != nil {
			return err
		}
		for _, step := range []struct {
			count *int64
			sql   string
			args  []any
		}{
			{&result.Requeued, `UPDATE app.jobs SET status = 'queued', lease_expires_at = NULL, updated_at = now()
				WHERE status = 'running' AND lease_expires_at < now() AND attempts < $1`, []any{maxJobAttempts}},
			{&result.DeletedSessions, `DELETE FROM app.sessions WHERE expires_at <= now()`, nil},
			{&result.DeletedAuditRecords, `DELETE FROM app.audit_log WHERE created_at < now() - make_interval(days => $1)`,
				[]any{auditRetentionDays}},
		} {
			tag, err := tx.Exec(ctx, step.sql, step.args...)
			if err != nil {
				return err
			}
			*step.count = tag.RowsAffected()
		}
		return tx.QueryRow(ctx, `SELECT EXISTS (SELECT FROM app.jobs WHERE status = 'queued')`).Scan(&waiting)
	})
	return result, waiting, err
}
