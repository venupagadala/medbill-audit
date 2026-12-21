package httpapi

import (
	"context"
	"crypto/subtle"
	"net/http"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

const (
	maxJobAttempts     = 3
	auditRetentionDays = 30
	failureReason      = "Processing failed after several attempts."
)

// Old rows are deleted a batch at a time, each in its own transaction, so a
// backlog too big for one run keeps the progress made. Another batch starts only
// while sweepReserve of the request's time is left. Variables so that tests can
// make them small.
var (
	sweepBatch   = 200
	sweepReserve = 4 * time.Second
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
// Every transaction that locks more than one of these locks the session first,
// then the case, then the job, the order in which a cascading delete takes them.
// Anything else that writes them must do the same, or the two can deadlock. The
// Python worker's locking rule is in docs/architecture/03-system-parts.md.
//
// attempts counts how often the worker has claimed a job.
func (s *Server) cleanUp(ctx context.Context) (result sweepResult, waiting bool, err error) {
	if result.Failed, result.Requeued, err = s.recoverJobs(ctx); err != nil {
		return result, false, err
	}
	if result.DeletedSessions, err = inBatches(ctx, s.deleteExpiredSessions); err != nil {
		return result, false, err
	}
	if result.DeletedAuditRecords, err = inBatches(ctx, s.deleteOldAuditRecords); err != nil {
		return result, false, err
	}
	err = s.DB.QueryRow(ctx, `SELECT EXISTS (SELECT FROM app.jobs WHERE status = 'queued')`).Scan(&waiting)
	return result, waiting, err
}

// inBatches repeats a deletion until a batch comes up short or time runs low. It
// always runs one, so every sweep makes progress.
func inBatches(ctx context.Context, deleteBatch func(context.Context, int) (int64, error)) (total int64, err error) {
	for {
		size := sweepBatch
		deleted, err := deleteBatch(ctx, size)
		total += deleted
		if err != nil || deleted < int64(size) {
			return total, err
		}
		if deadline, ok := ctx.Deadline(); ok && time.Until(deadline) < sweepReserve {
			return total, nil
		}
	}
}

func (s *Server) deleteOldAuditRecords(ctx context.Context, limit int) (int64, error) {
	tag, err := s.DB.Exec(ctx, `DELETE FROM app.audit_log WHERE id IN (
			SELECT id FROM app.audit_log WHERE created_at < now() - make_interval(days => $1)
			LIMIT $2 FOR UPDATE SKIP LOCKED
		)`, auditRetentionDays, limit)
	return tag.RowsAffected(), err
}

// recoverJobs fails the jobs that are out of attempts and requeues the other
// expired ones.
func (s *Server) recoverJobs(ctx context.Context) (failed, requeued int64, err error) {
	err = pgx.BeginFunc(ctx, s.DB, func(tx pgx.Tx) error {
		// The cases are locked before any of their jobs, and only jobs of locked
		// cases are changed.
		rows, err := tx.Query(ctx, `SELECT id FROM app.cases WHERE id IN (
				SELECT case_id FROM app.jobs
				WHERE (status = 'running' AND lease_expires_at < now()) OR (status = 'queued' AND attempts >= $1)
			) ORDER BY id FOR NO KEY UPDATE`, maxJobAttempts)
		if err != nil {
			return err
		}
		cases, err := pgx.CollectRows(rows, pgx.RowTo[contract.CaseId])
		if err != nil {
			return err
		}
		// Only reading and checking a bill fail the case, and only while it is being
		// processed. A question or letter draft leaves it alone and says so in an event.
		err = tx.QueryRow(ctx, `WITH failed AS (
				UPDATE app.jobs SET status = 'failed', lease_expires_at = NULL,
					last_error = 'attempts exhausted', updated_at = now()
				WHERE case_id = ANY($3) AND attempts >= $1
					AND (status = 'queued' OR (status = 'running' AND lease_expires_at < now()))
				RETURNING case_id, kind
			), stopped AS (
				UPDATE app.cases SET status = 'failed', failure_reason = $2, updated_at = now()
				WHERE id IN (SELECT case_id FROM failed WHERE kind IN ('extract', 'check'))
					AND status IN ('queued', 'extracting', 'checking')
				RETURNING id, session_id
			), logged AS (
				INSERT INTO app.audit_log (session_id, case_id, action) SELECT session_id, id, 'case.failed' FROM stopped
			), told AS (
				INSERT INTO app.case_events (case_id, type, message)
				SELECT case_id, 'error', CASE kind
					WHEN 'answer' THEN 'Your question could not be answered. Please ask it again.'
					ELSE 'The letter could not be drafted. Please try again.' END
				FROM failed WHERE kind IN ('answer', 'draft_letter')
			)
			SELECT count(*) FROM failed`, maxJobAttempts, failureReason, cases).Scan(&failed)
		if err != nil {
			return err
		}
		tag, err := tx.Exec(ctx, `UPDATE app.jobs SET status = 'queued', lease_expires_at = NULL, updated_at = now()
			WHERE case_id = ANY($2) AND status = 'running' AND lease_expires_at < now() AND attempts < $1`,
			maxJobAttempts, cases)
		requeued = tag.RowsAffected()
		return err
	})
	return failed, requeued, err
}

// deleteExpiredSessions removes up to limit of them with everything they own,
// recording each case deleted that way.
func (s *Server) deleteExpiredSessions(ctx context.Context, limit int) (deleted int64, err error) {
	err = pgx.BeginFunc(ctx, s.DB, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id FROM app.sessions WHERE expires_at <= now()
			ORDER BY expires_at, id LIMIT $1 FOR UPDATE`, limit)
		if err != nil {
			return err
		}
		sessions, err := pgx.CollectRows(rows, pgx.RowTo[contract.CaseId])
		if err != nil {
			return err
		}
		// Locking the cases skips any the user is deleting at this moment.
		_, err = tx.Exec(ctx, `WITH doomed AS (
				SELECT id, session_id FROM app.cases WHERE session_id = ANY($1) ORDER BY id FOR UPDATE
			)
			INSERT INTO app.audit_log (session_id, case_id, action) SELECT session_id, id, 'case.expired' FROM doomed`,
			sessions)
		if err != nil {
			return err
		}
		tag, err := tx.Exec(ctx, `DELETE FROM app.sessions WHERE id = ANY($1)`, sessions)
		deleted = tag.RowsAffected()
		return err
	})
	return deleted, err
}
