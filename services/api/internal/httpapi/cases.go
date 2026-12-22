package httpapi

import (
	"encoding/base64"
	"errors"
	"io/fs"
	"net/http"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	openapi_types "github.com/oapi-codegen/runtime/types"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

// Every query here is limited to the caller's session in its own SQL. A case that
// belongs to someone else, never existed or was deleted all match no row.

const (
	maxCasesPerSession = 20
	maxChangesPerDay   = 200
	defaultPageSize    = 20
	maxPageSize        = 100

	processedInAdvance = "This sample was read and checked in advance, so you do not have to wait."
)

// The statuses a user may set, each with the statuses it may follow
// (docs/architecture/02-main-flow.md).
var allowedFrom = map[contract.CaseUpdateStatus][]string{
	contract.CaseUpdateStatusDisputing: {"ready"},
	contract.CaseUpdateStatusClosed:    {"not_itemized", "ready", "disputing", "failed"},
}

const caseColumns = `id, title, status, failure_reason, deadline, outcome, created_at, updated_at`

// scanCase reads caseColumns, followed by any extra columns.
func scanCase(row pgx.Row, extra ...any) (contract.Case, error) {
	var c contract.Case
	var deadline *time.Time
	err := row.Scan(append([]any{
		&c.Id, &c.Title, &c.Status, &c.FailureReason, &deadline, &c.Outcome, &c.CreatedAt, &c.UpdatedAt,
	}, extra...)...)
	if deadline != nil {
		c.Deadline = &openapi_types.Date{Time: *deadline}
	}
	return c, err
}

// beginChange opens a transaction for one more audited change by the session. It
// writes the response and returns false once the day's changes are used up.
// Deleting is never refused: people can always remove their data, and they can
// only delete what they were allowed to create.
//
// Locking the session makes its requests take turns, on any copy of the service,
// so parallel ones cannot pass a limit together.
func (s *Server) beginChange(w http.ResponseWriter, r *http.Request, operation string) (pgx.Tx, bool) {
	ctx, session := r.Context(), sessionID(r)
	tx, err := s.DB.Begin(ctx)
	if err != nil {
		s.fail(w, operation, err)
		return nil, false
	}
	var changes int
	err = tx.QueryRow(ctx, `SELECT id FROM app.sessions WHERE id = $1 FOR NO KEY UPDATE`, session).Scan(&session)
	if err == nil {
		err = tx.QueryRow(ctx, `SELECT count(*) FROM app.audit_log WHERE session_id = $1
			AND action IN ('case.created', 'case.updated', 'case.retried', 'case.deleted')
			AND created_at > now() - interval '24 hours'`, session).Scan(&changes)
	}
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		writeUnauthorized(w)
	case err != nil:
		s.fail(w, operation, err)
	case changes >= maxChangesPerDay:
		writeError(w, http.StatusTooManyRequests, "too_many_requests", "Too many changes today. Please try again later.")
	default:
		return tx, true
	}
	_ = tx.Rollback(ctx)
	return nil, false
}

func (s *Server) CreateCase(w http.ResponseWriter, r *http.Request) {
	var body contract.CreateCaseJSONRequestBody
	if !decodeBody(w, r, &body) {
		return
	}
	i := slices.IndexFunc(s.Samples, func(sample Sample) bool { return sample.Id == body.SampleId })
	if i < 0 {
		writeError(w, http.StatusNotFound, "sample_not_found", "That sample does not exist.")
		return
	}
	sample, session, ctx := s.Samples[i], sessionID(r), r.Context()

	tx, ok := s.beginChange(w, r, "create case")
	if !ok {
		return
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var count int
	if err := tx.QueryRow(ctx, `SELECT count(*) FROM app.cases WHERE session_id = $1`, session).Scan(&count); err != nil {
		s.fail(w, "create case", err)
		return
	}
	if count >= maxCasesPerSession {
		writeError(w, http.StatusConflict, "case_limit_reached", "Delete a case before creating another.")
		return
	}

	created, err := scanCase(tx.QueryRow(ctx,
		`INSERT INTO app.cases (session_id, sample_id, title) VALUES ($1, $2, $3) RETURNING `+caseColumns,
		session, sample.Id, sample.Title))
	if err != nil {
		s.fail(w, "create case", err)
		return
	}
	batch := &pgx.Batch{}
	for _, doc := range sample.documents {
		batch.Queue(`INSERT INTO app.documents (case_id, kind, storage_path, content_sha256, page_count)
			VALUES ($1, $2, $3, $4, $5)`, created.Id, doc.kind, doc.path, doc.sha256, doc.pages)
	}
	if sample.results == nil {
		batch.Queue(`INSERT INTO app.jobs (case_id, kind) VALUES ($1, 'extract')`, created.Id)
	} else {
		queueResults(batch, created.Id, sample.results)
		created.Status = sample.results.Status
	}
	batch.Queue(`INSERT INTO app.audit_log (session_id, case_id, action) VALUES ($1, $2, 'case.created')`,
		session, created.Id)
	if err := tx.SendBatch(ctx, batch).Close(); err != nil {
		s.fail(w, "create case", err)
		return
	}
	if err := tx.Commit(ctx); err != nil {
		s.fail(w, "create case", err)
		return
	}
	if sample.results == nil {
		s.Waker.Wake()
	}
	writeJSON(w, http.StatusCreated, created)
}

// queueResults saves a sample's results as if a job had just produced them.
func queueResults(batch *pgx.Batch, caseID contract.CaseId, saved *results) {
	for _, e := range saved.Extractions {
		batch.Queue(`INSERT INTO app.extractions
			(case_id, kind, data, unclear_fields, pipeline_version, model_version, prompt_version)
			VALUES ($1, $2, $3, $4, $5, $6, $7)`,
			caseID, e.Kind, e.Data, e.UnclearFields, saved.PipelineVersion, saved.ModelVersion, saved.PromptVersion)
	}
	if saved.Audit != nil {
		batch.Queue(`INSERT INTO app.audits (case_id, data, rules_version) VALUES ($1, $2, $3)`,
			caseID, saved.Audit, saved.RulesVersion)
	}
	batch.Queue(`UPDATE app.cases SET status = $2 WHERE id = $1`, caseID, saved.Status)
	batch.Queue(`INSERT INTO app.case_events (case_id, type, message) VALUES ($1, 'status', $2)`,
		caseID, processedInAdvance)
}

func (s *Server) ListCases(w http.ResponseWriter, r *http.Request, params contract.ListCasesParams) {
	limit := defaultPageSize
	if params.Limit != nil {
		limit = *params.Limit
	}
	var before *time.Time
	var beforeID contract.CaseId
	if params.Cursor != nil {
		createdAt, id, err := decodeCursor(*params.Cursor)
		if err != nil {
			writeInvalid(w)
			return
		}
		before, beforeID = &createdAt, id
	}
	if limit < 1 || limit > maxPageSize {
		writeInvalid(w)
		return
	}

	// One extra row shows whether there is a next page.
	rows, err := s.DB.Query(r.Context(), `SELECT `+caseColumns+` FROM app.cases
		WHERE session_id = $1 AND ($2::timestamptz IS NULL OR (created_at, id) < ($2, $3))
		ORDER BY created_at DESC, id DESC LIMIT $4`, sessionID(r), before, beforeID, limit+1)
	if err != nil {
		s.fail(w, "list cases", err)
		return
	}
	cases, err := pgx.CollectRows(rows, func(row pgx.CollectableRow) (contract.Case, error) { return scanCase(row) })
	if err != nil {
		s.fail(w, "list cases", err)
		return
	}
	page := struct {
		Cases      []contract.Case `json:"cases"`
		NextCursor string          `json:"nextCursor,omitempty"`
	}{Cases: cases}
	if len(cases) > limit {
		last := cases[limit-1]
		page.Cases = cases[:limit]
		page.NextCursor = base64.RawURLEncoding.EncodeToString(
			[]byte(last.CreatedAt.Format(time.RFC3339Nano) + " " + last.Id.String()))
	}
	writeJSON(w, http.StatusOK, page)
}

func decodeCursor(cursor string) (createdAt time.Time, id contract.CaseId, err error) {
	raw, err := base64.RawURLEncoding.DecodeString(cursor)
	if err != nil {
		return createdAt, id, err
	}
	at, rawID, _ := strings.Cut(string(raw), " ")
	if createdAt, err = time.Parse(time.RFC3339Nano, at); err != nil {
		return createdAt, id, err
	}
	err = id.UnmarshalText([]byte(rawID))
	return createdAt, id, err
}

func (s *Server) GetCase(w http.ResponseWriter, r *http.Request, caseID contract.CaseId) {
	// One statement, so the parts agree with each other and share one owner check.
	row := s.DB.QueryRow(r.Context(), `SELECT `+caseColumns+`,
		(SELECT json_agg(json_build_object('kind', kind, 'pageCount', page_count) ORDER BY kind)
			FROM app.documents WHERE case_id = c.id),
		(SELECT data FROM app.extractions WHERE case_id = c.id AND kind = 'bill'),
		(SELECT data FROM app.extractions WHERE case_id = c.id AND kind = 'eob'),
		(SELECT jsonb_agg(field ORDER BY e.kind, position) FROM app.extractions e,
			jsonb_array_elements(e.unclear_fields) WITH ORDINALITY AS u(field, position) WHERE e.case_id = c.id),
		(SELECT data FROM app.audits WHERE case_id = c.id)
		FROM app.cases c WHERE c.id = $1 AND c.session_id = $2`, caseID, sessionID(r))

	detail := contract.CaseDetail{Documents: []contract.DocumentFile{}}
	var err error
	detail.Case, err = scanCase(row, &detail.Documents, &detail.Bill, &detail.Eob, &detail.UnclearFields, &detail.Audit)
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		writeCaseNotFound(w)
	case err != nil:
		s.fail(w, "get case", err)
	default:
		writeJSON(w, http.StatusOK, detail)
	}
}

func (s *Server) UpdateCase(w http.ResponseWriter, r *http.Request, caseID contract.CaseId) {
	var body contract.CaseUpdate
	if !decodeBody(w, r, &body) {
		return
	}
	if body == (contract.CaseUpdate{}) ||
		(body.Status != nil && !body.Status.Valid()) ||
		(body.Outcome != nil && !body.Outcome.Valid()) {
		writeInvalid(w)
		return
	}
	var from []string
	if body.Status != nil {
		from = allowedFrom[*body.Status]
	}
	var deadline *time.Time
	if body.Deadline != nil {
		deadline = &body.Deadline.Time
	}

	ctx := r.Context()
	tx, ok := s.beginChange(w, r, "update case")
	if !ok {
		return
	}
	defer func() { _ = tx.Rollback(ctx) }()

	// The status condition is part of the update, so a concurrent change cannot slip past it.
	updated, err := scanCase(tx.QueryRow(ctx, `WITH updated AS (
			UPDATE app.cases SET status = COALESCE($3::text, status), deadline = COALESCE($4::date, deadline),
				outcome = COALESCE($5::text, outcome), updated_at = now()
			WHERE id = $1 AND session_id = $2 AND ($3::text IS NULL OR status = ANY($6))
				AND ($3::text IS DISTINCT FROM 'closed' OR COALESCE($5::text, outcome) IS NOT NULL)
			RETURNING *
		), logged AS (
			INSERT INTO app.audit_log (session_id, case_id, action) SELECT session_id, id, 'case.updated' FROM updated
		)
		SELECT `+caseColumns+` FROM updated`,
		caseID, sessionID(r), body.Status, deadline, body.Outcome, from))
	if errors.Is(err, pgx.ErrNoRows) {
		s.writeUpdateRefused(w, r, tx, caseID, from)
		return
	}
	if err == nil {
		err = tx.Commit(ctx)
	}
	switch {
	case err != nil:
		s.fail(w, "update case", err)
	default:
		writeJSON(w, http.StatusOK, updated)
	}
}

// writeUpdateRefused says why no row matched: there is no such case, its status
// cannot change that way, or closing it needs an outcome.
func (s *Server) writeUpdateRefused(w http.ResponseWriter, r *http.Request, tx pgx.Tx, caseID contract.CaseId, from []string) {
	var status string
	err := tx.QueryRow(r.Context(), `SELECT status FROM app.cases WHERE id = $1 AND session_id = $2`,
		caseID, sessionID(r)).Scan(&status)
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		writeCaseNotFound(w)
	case err != nil:
		s.fail(w, "update case", err)
	case slices.Contains(from, status):
		// The status may change, so what stopped it is the missing outcome.
		writeError(w, http.StatusConflict, "outcome_required", "Record an outcome to close the case.")
	default:
		writeError(w, http.StatusConflict, "status_change_not_allowed", "The case cannot move to that status.")
	}
}

// RetryCase queues a failed case again. It repeats the step that failed, so that
// values the user already confirmed are not read from the document again.
func (s *Server) RetryCase(w http.ResponseWriter, r *http.Request, caseID contract.CaseId) {
	ctx := r.Context()
	tx, ok := s.beginChange(w, r, "retry case")
	if !ok {
		return
	}
	defer func() { _ = tx.Rollback(ctx) }()

	// Locked, so that the status holds until the change is saved.
	var status string
	err := tx.QueryRow(ctx, `SELECT status FROM app.cases WHERE id = $1 AND session_id = $2 FOR NO KEY UPDATE`,
		caseID, sessionID(r)).Scan(&status)
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		writeCaseNotFound(w)
		return
	case err != nil:
		s.fail(w, "retry case", err)
		return
	case status != "failed":
		writeError(w, http.StatusConflict, "status_change_not_allowed", "Only a case that failed can be tried again.")
		return
	}
	queued, err := scanCase(tx.QueryRow(ctx, `WITH job AS (
			INSERT INTO app.jobs (case_id, kind) SELECT case_id, kind FROM app.jobs
			WHERE case_id = $1 AND kind IN ('extract', 'check') ORDER BY created_at DESC LIMIT 1
		), logged AS (
			INSERT INTO app.audit_log (session_id, case_id, action) VALUES ($2, $1, 'case.retried')
		)
		UPDATE app.cases SET status = 'queued', failure_reason = NULL, updated_at = now()
		WHERE id = $1 RETURNING `+caseColumns, caseID, sessionID(r)))
	if err == nil {
		err = tx.Commit(ctx)
	}
	if err != nil {
		s.fail(w, "retry case", err)
		return
	}
	s.Waker.Wake()
	writeJSON(w, http.StatusAccepted, queued)
}

func (s *Server) DeleteCase(w http.ResponseWriter, r *http.Request, caseID contract.CaseId) {
	// The schema cascades to everything made for the case. Sample files are shared and stay.
	tag, err := s.DB.Exec(r.Context(), `WITH deleted AS (
			DELETE FROM app.cases WHERE id = $1 AND session_id = $2 RETURNING id, session_id
		)
		INSERT INTO app.audit_log (session_id, case_id, action) SELECT session_id, id, 'case.deleted' FROM deleted`,
		caseID, sessionID(r))
	switch {
	case err != nil:
		s.fail(w, "delete case", err)
	case tag.RowsAffected() == 0:
		writeCaseNotFound(w)
	default:
		w.WriteHeader(http.StatusNoContent)
	}
}

func (s *Server) GetDocument(w http.ResponseWriter, r *http.Request, caseID contract.CaseId, kind contract.DocumentKind) {
	if !kind.Valid() {
		writeDocumentNotFound(w)
		return
	}
	var path string
	err := s.DB.QueryRow(r.Context(), `SELECT d.storage_path FROM app.documents d
		JOIN app.cases c ON c.id = d.case_id
		WHERE c.id = $1 AND c.session_id = $2 AND d.kind = $3`, caseID, sessionID(r), string(kind)).Scan(&path)
	if errors.Is(err, pgx.ErrNoRows) {
		writeDocumentNotFound(w)
		return
	}
	var data []byte
	if err == nil {
		// Documents refuses paths that leave its directory.
		data, err = fs.ReadFile(s.Documents, path)
	}
	if err != nil {
		s.fail(w, "get document", err)
		return
	}
	w.Header().Set("Content-Type", "application/pdf")
	w.Header().Set("Content-Length", strconv.Itoa(len(data)))
	if _, err := w.Write(data); err != nil {
		s.Log.Warn("write document", "error_type", errorType(err))
	}
}

func (s *Server) ListCaseEvents(w http.ResponseWriter, r *http.Request, caseID contract.CaseId, params contract.ListCaseEventsParams) {
	var after int64
	if params.After != nil {
		after = *params.After
	}
	if after < 0 {
		writeInvalid(w)
		return
	}
	// The outer join gives an owned case with no new events one empty row, and
	// any other case no row at all.
	rows, err := s.DB.Query(r.Context(), `SELECT e.id, e.type, e.message, e.created_at FROM app.cases c
		LEFT JOIN app.case_events e ON e.case_id = c.id AND e.id > $3
		WHERE c.id = $1 AND c.session_id = $2 ORDER BY e.id`, caseID, sessionID(r), after)
	if err != nil {
		s.fail(w, "list events", err)
		return
	}
	defer rows.Close()

	events, found := []contract.CaseEvent{}, false
	for rows.Next() {
		found = true
		var id *int64
		var kind, message *string
		var createdAt *time.Time
		if err := rows.Scan(&id, &kind, &message, &createdAt); err != nil {
			s.fail(w, "list events", err)
			return
		}
		if id != nil {
			events = append(events, contract.CaseEvent{
				Id: *id, Type: contract.CaseEventType(*kind), Message: *message, CreatedAt: *createdAt,
			})
		}
	}
	switch {
	case rows.Err() != nil:
		s.fail(w, "list events", rows.Err())
	case !found:
		writeCaseNotFound(w)
	default:
		writeJSON(w, http.StatusOK, map[string][]contract.CaseEvent{"events": events})
	}
}

func writeCaseNotFound(w http.ResponseWriter) {
	writeError(w, http.StatusNotFound, "case_not_found", "That case does not exist.")
}

func writeDocumentNotFound(w http.ResponseWriter) {
	writeError(w, http.StatusNotFound, "document_not_found", "That document does not exist.")
}
