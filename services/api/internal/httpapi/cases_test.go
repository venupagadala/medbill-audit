package httpapi

import (
	"bytes"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"slices"
	"strconv"
	"strings"
	"sync"
	"testing"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

const (
	nothingSaved = `(SELECT id FROM app.cases UNION ALL SELECT id FROM app.documents
		UNION ALL SELECT id FROM app.jobs) rows`
	billJSON = `{"provider":"Fictional Clinic","accountNumber":"A-1","statementDate":"2026-11-05","lines":[],
		"totals":{"chargesCents":100,"patientDueCents":50}}`
	eobJSON = `{"plan":"Fictional Plan","claimNumber":"C-1","provider":"Fictional Clinic","lines":[],"patientOwesCents":50}`
)

func TestCreateCaseSavesTheCaseItsDocumentsAndAJob(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	var created contract.Case
	a.expect(http.StatusCreated, "POST", "/v1/cases", token, `{"sampleId":"er-001"}`, &created)

	if created.Status != "queued" || created.Title != "Emergency visit with chest image" || created.CreatedAt.IsZero() {
		t.Fatalf("got %+v", created)
	}
	if a.count(`app.jobs WHERE case_id = $1 AND kind = 'extract' AND status = 'queued'`, created.Id) != 1 {
		t.Fatal("want one queued extract job")
	}
	documents := `app.documents WHERE case_id = $1 AND page_count = 1 AND length(content_sha256) = 64
		AND storage_path = 'er-001/' || kind || '.pdf'`
	if a.count(documents, created.Id) != 2 {
		t.Fatal("want the bill and the EOB")
	}
}

func TestCreateCaseSavesNothingWhenItFails(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	a.expect(http.StatusNotFound, "POST", "/v1/cases", token, `{"sampleId":"../er-001"}`, nil)
	if a.count(nothingSaved) != 0 {
		t.Fatal("an unknown sample saved something")
	}

	a.exec(`ALTER TABLE app.jobs ADD CONSTRAINT refuse CHECK (false)`)
	a.expect(http.StatusInternalServerError, "POST", "/v1/cases", token, `{"sampleId":"er-001"}`, nil)
	if a.count(nothingSaved) != 0 {
		t.Fatal("a failed job insert left rows behind")
	}
}

func TestListCasesPagesNewestFirst(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	want := []string{a.createCase(token), a.createCase(token), a.createCase(token)}
	slices.Reverse(want)

	var got []string
	path := "/v1/cases?limit=2"
	for pages := 0; path != ""; pages++ {
		if pages == 2 {
			t.Fatal("too many pages")
		}
		var page struct {
			Cases      []contract.Case
			NextCursor string
		}
		a.expect(http.StatusOK, "GET", path, token, "", &page)
		if len(page.Cases) > 2 {
			t.Fatalf("%d cases on a page limited to 2", len(page.Cases))
		}
		for _, c := range page.Cases {
			got = append(got, "/v1/cases/"+c.Id.String())
		}
		path = ""
		if page.NextCursor != "" {
			path = "/v1/cases?limit=2&cursor=" + page.NextCursor
		}
	}
	if !slices.Equal(got, want) {
		t.Fatalf("got %v, want %v", got, want)
	}
}

func TestInvalidRequestsAreRefused(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	path := a.createCase(token)
	for _, request := range [][3]string{
		{"GET", "/v1/cases?limit=0", ""},
		{"GET", "/v1/cases?limit=101", ""},
		{"GET", "/v1/cases?cursor=nonsense", ""},
		{"GET", "/v1/cases/not-a-uuid", ""},
		{"GET", path + "/events?after=-1", ""},
		{"POST", "/v1/cases", ``},
		{"POST", "/v1/cases", `{"sampleId":"er-001","extra":1}`},
		{"POST", "/v1/cases", `{"sampleId":"er-001"}{}`},
		{"PATCH", path, `{}`},
		{"PATCH", path, `{"status":"ready"}`},
		{"PATCH", path, `{"outcome":"won"}`},
		{"PATCH", path, `{"deadline":"soon"}`},
		{"PATCH", path, `{"title":"x"}`},
	} {
		response := a.do(request[0], request[1], token, request[2])
		if response.Code != http.StatusBadRequest {
			t.Errorf("%v: got %d %s", request, response.Code, response.Body)
		}
	}
}

func TestGetCaseReturnsDocumentsAndResults(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	path := a.createCase(token)

	var detail contract.CaseDetail
	a.expect(http.StatusOK, "GET", path, token, "", &detail)
	want := []contract.DocumentFile{{Kind: "bill", PageCount: 1}, {Kind: "eob", PageCount: 1}}
	if !slices.Equal(detail.Documents, want) || detail.Bill != nil || detail.Eob != nil || detail.Audit != nil {
		t.Fatalf("got %+v", detail)
	}

	for kind, data := range map[string]string{"bill": billJSON, "eob": eobJSON} {
		a.exec(`INSERT INTO app.extractions (case_id, kind, data, unclear_fields, pipeline_version, model_version, prompt_version)
			SELECT id, $1, $2, jsonb_build_array(jsonb_build_object('path', '/' || $1, 'reason', 'blurred')), '1', '1', '1'
			FROM app.cases`, kind, data)
	}
	a.exec(`INSERT INTO app.audits (case_id, data, rules_version)
		SELECT id, '{"checks":[{"check":"duplicate_charge","status":"completed"}],"findings":[]}', '1' FROM app.cases`)

	a.expect(http.StatusOK, "GET", path, token, "", &detail)
	if detail.Bill == nil || detail.Bill.Provider == nil || *detail.Bill.Provider != "Fictional Clinic" ||
		detail.Eob == nil || detail.Eob.ClaimNumber == nil || *detail.Eob.ClaimNumber != "C-1" ||
		detail.Audit == nil || len(detail.Audit.Checks) != 1 ||
		detail.UnclearFields == nil || len(*detail.UnclearFields) != 2 || (*detail.UnclearFields)[0].Path != "/bill" {
		t.Fatalf("got %+v", detail)
	}
}

func TestListCaseEventsReturnsThoseAfterTheGivenID(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	path := a.createCase(token)
	var list struct{ Events []contract.CaseEvent }

	response := a.do("GET", path+"/events", token, "")
	if response.Code != http.StatusOK || response.Body.String() != "{\"events\":[]}\n" {
		t.Fatalf("got %d %s", response.Code, response.Body)
	}

	a.exec(`INSERT INTO app.case_events (case_id, type, message) SELECT id, 'step', m FROM app.cases, unnest(ARRAY['one','two']) m`)
	a.expect(http.StatusOK, "GET", path+"/events", token, "", &list)
	if len(list.Events) != 2 || list.Events[0].Message != "one" {
		t.Fatalf("got %+v", list)
	}
	first := list.Events[0].Id
	a.expect(http.StatusOK, "GET", path+"/events?after="+strconv.FormatInt(first, 10), token, "", &list)
	if len(list.Events) != 1 || list.Events[0].Message != "two" {
		t.Fatalf("got %+v", list)
	}
}

func TestGetDocumentReturnsThePDF(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	path := a.createCase(token)
	for _, kind := range []string{"bill", "eob"} {
		want, err := os.ReadFile(samplesDir + "/er-001/" + kind + ".pdf")
		if err != nil {
			t.Fatal(err)
		}
		response := a.do("GET", path+"/documents/"+kind, token, "")
		if response.Code != http.StatusOK || response.Header().Get("Content-Type") != "application/pdf" ||
			!bytes.Equal(response.Body.Bytes(), want) {
			t.Fatalf("%s: got %d %s", kind, response.Code, response.Header())
		}
	}
	// Including bytes the database would refuse as text.
	for _, kind := range []string{"letter", "%00", "%ff"} {
		var refused contract.Error
		a.expect(http.StatusNotFound, "GET", path+"/documents/"+kind, token, "", &refused)
		if refused.Code != "document_not_found" {
			t.Errorf("%s: got %s", kind, refused.Code)
		}
	}
}

func TestGetDocumentNeverLeavesTheSamplesDirectory(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	path := a.createCase(token)
	a.exec(`UPDATE app.documents SET storage_path = '../pyproject.toml'`)

	response := a.do("GET", path+"/documents/bill", token, "")
	if response.Code != http.StatusInternalServerError || strings.Contains(response.Body.String(), "[project]") {
		t.Fatalf("got %d %s", response.Code, response.Body)
	}
}

func TestStatusChangesFollowTheStateTable(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	path := a.createCase(token)
	allowed := map[string][]string{
		"disputing": {"ready"},
		"closed":    {"not_itemized", "ready", "disputing", "failed"},
	}
	statuses := []string{
		"queued", "extracting", "needs_review", "checking", "not_itemized", "ready", "disputing", "failed", "closed",
	}
	for target, from := range allowed {
		for _, status := range statuses {
			a.exec(`UPDATE app.cases SET status = $1`, status)
			response := a.do("PATCH", path, token, `{"status":"`+target+`","outcome":"withdrawn"}`)
			want, wantStatus := http.StatusConflict, status
			if slices.Contains(from, status) {
				want, wantStatus = http.StatusOK, target
			}
			if response.Code != want || a.count(`app.cases WHERE status = $1`, wantStatus) != 1 {
				t.Errorf("%s to %s: got %d %s", status, target, response.Code, response.Body)
			}
		}
	}
}

func TestUpdateCaseRecordsDeadlineAndOutcome(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	path := a.createCase(token)
	var updated contract.Case
	a.expect(http.StatusOK, "PATCH", path, token, `{"deadline":"2027-01-31"}`, nil)
	a.expect(http.StatusOK, "PATCH", path, token, `{"outcome":"corrected"}`, &updated)
	if updated.Deadline == nil || updated.Deadline.Format("2006-01-02") != "2027-01-31" ||
		updated.Outcome == nil || *updated.Outcome != "corrected" || updated.Status != "queued" ||
		!updated.UpdatedAt.After(updated.CreatedAt) {
		t.Fatalf("got %+v", updated)
	}
}

func TestChangesAreAudited(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	path := a.createCase(token)
	a.expect(http.StatusOK, "PATCH", path, token, `{"deadline":"2027-01-31"}`, nil)
	a.expect(http.StatusConflict, "PATCH", path, token, `{"status":"closed"}`, nil)
	a.expect(http.StatusNoContent, "DELETE", path, token, "", nil)

	for _, action := range []string{"case.created", "case.updated", "case.deleted"} {
		matching := `app.audit_log l JOIN app.sessions s ON s.id = l.session_id
			WHERE l.action = $1 AND l.case_id = $2 AND s.token_hash = $3`
		if got := a.count(matching, action, strings.TrimPrefix(path, "/v1/cases/"), hashToken(token)); got != 1 {
			t.Errorf("%s: %d records", action, got)
		}
	}
	if a.count("app.audit_log") != 3 {
		t.Fatal("refused requests must not be recorded as changes")
	}
	if a.count(nothingSaved) != 0 {
		t.Fatal("deleting a case left rows behind")
	}
}

func TestASessionHoldsAtMost20CasesEvenWhenCreatedAtOnce(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	for range 15 {
		a.createCase(token)
	}
	codes := make(chan int, 10)
	var requests sync.WaitGroup
	for range 10 {
		requests.Go(func() { codes <- a.do("POST", "/v1/cases", token, `{"sampleId":"er-001"}`).Code })
	}
	requests.Wait()
	close(codes)
	results := map[int]int{}
	for code := range codes {
		results[code]++
	}
	if results[http.StatusCreated] != 5 || results[http.StatusConflict] != 5 || a.count("app.cases") != 20 {
		t.Fatalf("got %v and %d cases", results, a.count("app.cases"))
	}
	a.createCase(a.session())
}

func TestLargeBodiesAreRefused(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	body := `{"sampleId":"` + strings.Repeat("x", maxBodyBytes) + `"}`
	a.expect(http.StatusRequestEntityTooLarge, "POST", "/v1/cases", token, body, nil)
	a.expect(http.StatusRequestEntityTooLarge, "GET", "/v1/cases", token, body, nil) // even where unread

	// A body sent without a length is cut off while it is read.
	request := httptest.NewRequest("POST", "/v1/cases", io.MultiReader(strings.NewReader(body)))
	request.Header.Set("Authorization", "Bearer "+token)
	response := httptest.NewRecorder()
	a.handler.ServeHTTP(response, request)
	if response.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("got %d %s", response.Code, response.Body)
	}
}

func TestOnlyTheWebAddressMayCallFromABrowser(t *testing.T) {
	a := newAPI(t)
	call := func(method, origin string) *httptest.ResponseRecorder {
		request := httptest.NewRequest(method, "/v1/sessions", nil)
		request.Header.Set("Origin", origin)
		response := httptest.NewRecorder()
		a.handler.ServeHTTP(response, request)
		return response
	}

	preflight := call("OPTIONS", webOrigin)
	if preflight.Code != http.StatusNoContent ||
		preflight.Header().Get("Access-Control-Allow-Origin") != webOrigin ||
		!strings.Contains(preflight.Header().Get("Access-Control-Allow-Headers"), "Authorization") {
		t.Fatalf("got %d %s", preflight.Code, preflight.Header())
	}
	if allowed := call("POST", webOrigin); allowed.Code != http.StatusCreated ||
		allowed.Header().Get("Access-Control-Allow-Origin") != webOrigin {
		t.Fatalf("got %d %s", allowed.Code, allowed.Header())
	}
	for _, origin := range []string{"http://evil.example", webOrigin + ".evil.example", "null"} {
		for _, method := range []string{"OPTIONS", "POST"} {
			response := call(method, origin)
			if response.Code != http.StatusForbidden || response.Header().Get("Access-Control-Allow-Origin") != "" {
				t.Errorf("%s from %s: got %d %s", method, origin, response.Code, response.Header())
			}
		}
	}
	if a.count("app.sessions") != 1 {
		t.Fatal("a refused origin created a session")
	}
}

func TestResponsesCarrySecurityHeaders(t *testing.T) {
	a := newAPI(t)
	for _, path := range []string{"/healthz", "/v1/cases", "/nothing-here"} {
		header := a.do("GET", path, "", "").Header()
		for name, want := range map[string]string{
			"Cache-Control":             "no-store",
			"Content-Security-Policy":   "default-src 'none'; frame-ancestors 'none'",
			"Referrer-Policy":           "no-referrer",
			"Strict-Transport-Security": "max-age=31536000; includeSubDomains",
			"X-Content-Type-Options":    "nosniff",
			"X-Frame-Options":           "DENY",
		} {
			if got := header.Get(name); got != want {
				t.Errorf("%s %s: got %q", path, name, got)
			}
		}
	}
}

func TestLogsHoldNoTokensBillTextOrBodies(t *testing.T) {
	a := newAPI(t, func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusInternalServerError) })
	token := a.session()
	path := a.createCase(token)
	a.wake()
	a.do("GET", path+"/documents/bill", token, "")
	a.do("GET", "/v1/cases?cursor=MARKER-QUERY", token, "")
	a.do("POST", "/v1/cases", token, `{"MARKER-BODY":1}`)
	a.do("GET", "/MARKER-PATH", token, "")
	a.do("GET", path, "MARKER-TOKEN", "")
	a.do("POST", "/internal/sweep", "MARKER-SECRET", "")
	a.do("POST", "/internal/sweep", sweepSecret, "")

	// Database errors can quote stored values.
	a.exec(`CREATE FUNCTION app.refuse() RETURNS trigger LANGUAGE plpgsql AS
		$$ BEGIN RAISE EXCEPTION 'MARKER-BILL-TEXT'; END $$`)
	a.exec(`CREATE TRIGGER refuse BEFORE INSERT ON app.jobs FOR EACH ROW EXECUTE FUNCTION app.refuse()`)
	a.expect(http.StatusInternalServerError, "POST", "/v1/cases", token, `{"sampleId":"er-001"}`, nil)
	a.exec(`UPDATE app.documents SET storage_path = 'MARKER-STORED-PATH'`)
	a.expect(http.StatusInternalServerError, "GET", path+"/documents/bill", token, "", nil)
	a.waker.calls.Wait()

	logs := a.logs.String()
	for _, expected := range []string{"request failed", "wake failed", `"route":"GET /v1/cases/{caseId}"`} {
		if !strings.Contains(logs, expected) {
			t.Fatalf("the logs lack %q:\n%s", expected, logs)
		}
	}
	for _, secret := range []string{token, wakeSecret, sweepSecret, "MARKER", "Example Valley", "er-001"} {
		if strings.Contains(logs, secret) {
			t.Errorf("the logs contain %q:\n%s", secret, logs)
		}
	}
}

// changes records that the session already changed cases this many times.
func (a *testAPI) changes(token string, count int, age string) {
	a.t.Helper()
	a.exec(`INSERT INTO app.audit_log (session_id, action, created_at)
		SELECT id, 'case.updated', now() - $3::interval FROM app.sessions, generate_series(1, $2)
		WHERE token_hash = $1`, hashToken(token), count, age)
}

func TestASessionMakesAtMost200ChangesADay(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	a.changes(token, 500, "25 hours")
	a.changes(token, 196, "23 hours")
	a.exec(`INSERT INTO app.audit_log (session_id, action) SELECT id, 'case.retried' FROM app.sessions WHERE token_hash = $1`,
		hashToken(token))
	path := a.createCase(token)

	// Two changes are left, however many requests ask at once.
	codes := make(chan int, 8)
	var requests sync.WaitGroup
	for range 8 {
		requests.Go(func() { codes <- a.do("POST", "/v1/cases", token, `{"sampleId":"er-001"}`).Code })
	}
	requests.Wait()
	close(codes)
	results := map[int]int{}
	for code := range codes {
		results[code]++
	}
	if results[http.StatusCreated] != 2 || results[http.StatusTooManyRequests] != 6 {
		t.Fatalf("got %v", results)
	}
	a.expect(http.StatusTooManyRequests, "PATCH", path, token, `{"deadline":"2027-01-31"}`, nil)
	a.expect(http.StatusTooManyRequests, "POST", path+"/retry", token, "", nil)
	a.expect(http.StatusNoContent, "DELETE", path, token, "", nil) // removing data always works
	a.expect(http.StatusTooManyRequests, "POST", "/v1/cases", token, `{"sampleId":"er-001"}`, nil)
	a.createCase(a.session())
}

func TestClosingACaseNeedsAnOutcome(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	sentNow, recordedEarlier := a.createCase(token), a.createCase(token)
	a.exec(`UPDATE app.cases SET status = 'ready'`)

	var refused contract.Error
	a.expect(http.StatusConflict, "PATCH", sentNow, token, `{"status":"closed","deadline":"2027-01-31"}`, &refused)
	if refused.Code != "outcome_required" || a.count(`app.cases WHERE status = 'ready' AND deadline IS NULL`) != 2 {
		t.Fatalf("got %+v", refused)
	}
	a.expect(http.StatusOK, "PATCH", sentNow, token, `{"status":"closed","outcome":"not_disputed"}`, nil)
	a.expect(http.StatusOK, "PATCH", recordedEarlier, token, `{"outcome":"corrected"}`, nil)
	a.expect(http.StatusOK, "PATCH", recordedEarlier, token, `{"status":"closed"}`, nil)
}

func TestACaseFromASampleWithSavedResultsIsReadyAtOnce(t *testing.T) {
	a := newAPI(t)
	if a.results == nil {
		t.Fatal("er-001 has no saved results")
	}
	a.samples[0].results = a.results
	token := a.session()
	var created contract.Case
	a.expect(http.StatusCreated, "POST", "/v1/cases", token, `{"sampleId":"er-001"}`, &created)
	if created.Status != "ready" {
		t.Fatalf("got %+v", created)
	}

	path := "/v1/cases/" + created.Id.String()
	var detail contract.CaseDetail
	a.expect(http.StatusOK, "GET", path, token, "", &detail)
	if detail.Case.Status != "ready" || detail.Bill == nil || len(detail.Bill.Lines) != 10 || detail.Eob == nil ||
		detail.Audit == nil || len(detail.Audit.Checks) != 4 || len(detail.Audit.Findings) == 0 {
		t.Fatalf("got %+v", detail)
	}
	var list struct{ Events []contract.CaseEvent }
	a.expect(http.StatusOK, "GET", path+"/events", token, "", &list)
	if len(list.Events) != 1 || list.Events[0].Message != processedInAdvance {
		t.Fatalf("got %+v", list)
	}
	versions := `app.audits a JOIN app.extractions e USING (case_id) WHERE a.rules_version = $1 AND
		e.pipeline_version = $2 AND e.model_version IS NULL AND e.prompt_version IS NULL`
	r := a.results
	if a.count(versions, r.RulesVersion, r.PipelineVersion) != 2 {
		t.Fatal("the versions were not saved")
	}
	a.waker.calls.Wait()
	if a.count("app.jobs") != 0 || len(a.wakes) != 0 {
		t.Fatal("a job was queued for results that already exist")
	}
}

func TestRetryQueuesTheStepThatFailed(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	for _, kind := range []string{"extract", "check"} {
		caseID := a.job(token, "failed", "failed", 3, nil)
		path := "/v1/cases/" + caseID
		a.exec(`UPDATE app.cases SET failure_reason = 'It broke.' WHERE id = $1`, caseID)
		a.exec(`UPDATE app.jobs SET kind = $2 WHERE case_id = $1`, caseID, kind)
		// A later failed question must not be repeated in its place.
		a.exec(`INSERT INTO app.jobs (case_id, kind, status, created_at)
			VALUES ($1, 'answer', 'failed', now() + interval '1 second')`, caseID)

		var queued contract.Case
		a.expect(http.StatusAccepted, "POST", path+"/retry", token, "", &queued)
		if queued.Status != "queued" || queued.FailureReason != nil {
			t.Fatalf("%s: got %+v", kind, queued)
		}
		a.wake()
		if a.count(`app.jobs WHERE case_id = $1 AND kind = $2 AND status = 'queued' AND attempts = 0`, caseID, kind) != 1 ||
			a.count(`app.audit_log WHERE case_id = $1 AND action = 'case.retried'`, caseID) != 1 {
			t.Fatalf("%s: want one new job and one audit record", kind)
		}
		// Asking twice does not queue a second job.
		a.expect(http.StatusConflict, "POST", path+"/retry", token, "", nil)
		if a.count(`app.jobs WHERE case_id = $1 AND status = 'queued'`, caseID) != 1 {
			t.Fatalf("%s: queued twice", kind)
		}
	}
}

func TestRetryAfterAFailedCheckKeepsWhatTheUserConfirmed(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	caseID := a.job(token, "failed", "done", 1, nil)
	a.exec(`INSERT INTO app.jobs (case_id, kind, status, attempts, created_at)
		VALUES ($1, 'check', 'failed', 3, now() + interval '1 second')`, caseID)
	a.exec(`INSERT INTO app.extractions (case_id, kind, data, pipeline_version) VALUES ($1, 'bill', $2, '1')`,
		caseID, billJSON)

	a.expect(http.StatusAccepted, "POST", "/v1/cases/"+caseID+"/retry", token, "", nil)
	if a.count(`app.jobs WHERE case_id = $1 AND kind = 'check' AND status = 'queued'`, caseID) != 1 ||
		a.count(`app.jobs WHERE case_id = $1 AND status = 'queued'`, caseID) != 1 {
		t.Fatal("want only the check queued again")
	}
	if a.count(`app.extractions WHERE case_id = $1 AND data = $2::jsonb AND unclear_fields = '[]'`, caseID, billJSON) != 1 {
		t.Fatal("the confirmed values changed")
	}
}

func TestOnlyAFailedCaseCanBeRetried(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	path := a.createCase(token)
	for _, status := range []string{
		"queued", "extracting", "needs_review", "checking", "not_itemized", "ready", "disputing", "closed",
	} {
		a.exec(`UPDATE app.cases SET status = $1`, status)
		var refused contract.Error
		a.expect(http.StatusConflict, "POST", path+"/retry", token, "", &refused)
		if refused.Code != "status_change_not_allowed" || a.count("app.jobs") != 1 {
			t.Errorf("%s: got %+v", status, refused)
		}
	}
}
