package httpapi

import (
	"context"
	"encoding/json"
	"net/http"
	"sync"
	"testing"
	"time"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

func (a *testAPI) sweep() (result sweepResult) {
	a.t.Helper()
	a.expect(http.StatusOK, "POST", "/internal/sweep", sweepSecret, "", &result)
	return result
}

// job creates a case and puts it and its job in the given states.
func (a *testAPI) job(token, caseStatus, jobStatus string, attempts int, leaseSeconds any) (caseID string) {
	a.t.Helper()
	caseID = a.createCase(token)[len("/v1/cases/"):]
	a.wake()
	a.exec(`UPDATE app.cases SET status = $2 WHERE id = $1`, caseID, caseStatus)
	a.exec(`UPDATE app.jobs SET status = $2, attempts = $3,
		lease_expires_at = now() + make_interval(secs => $4) WHERE case_id = $1`,
		caseID, jobStatus, attempts, leaseSeconds)
	return caseID
}

func (a *testAPI) states(caseID string) (states [2]string) {
	a.t.Helper()
	err := a.db.QueryRow(context.Background(), `SELECT c.status, j.status FROM app.cases c
		JOIN app.jobs j ON j.case_id = c.id WHERE c.id = $1`, caseID).Scan(&states[0], &states[1])
	if err != nil {
		a.t.Fatal(err)
	}
	return states
}

func TestSweepNeedsItsOwnSecret(t *testing.T) {
	a := newAPI(t)
	for name, token := range map[string]string{
		"no token": "", "a session token": a.session(), "the wake secret": wakeSecret,
		"a prefix of the secret": sweepSecret[:len(sweepSecret)-1],
	} {
		if response := a.do("POST", "/internal/sweep", token, ""); response.Code != http.StatusUnauthorized {
			t.Errorf("%s: got %d %s", name, response.Code, response.Body)
		}
	}
	a.expect(http.StatusMethodNotAllowed, "GET", "/internal/sweep", sweepSecret, "", nil)
}

func TestSweepRequeuesExpiredLeasesAndFailsAfterThreeAttempts(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	expired := a.job(token, "extracting", "running", 2, -1)
	live := a.job(token, "extracting", "running", 3, 60)
	exhausted := a.job(token, "checking", "running", 3, -1)
	gaveBack := a.job(token, "extracting", "queued", 3, nil)
	finished := a.job(token, "ready", "running", 3, -1)

	if got := a.sweep(); got != (sweepResult{Requeued: 1, Failed: 3}) {
		t.Fatalf("got %+v", got)
	}
	for name, want := range map[string]struct {
		id     string
		states [2]string
	}{
		"expired lease":                {expired, [2]string{"extracting", "queued"}},
		"live lease":                   {live, [2]string{"extracting", "running"}},
		"third attempt expired":        {exhausted, [2]string{"failed", "failed"}},
		"third attempt handed back":    {gaveBack, [2]string{"failed", "failed"}},
		"a finished case stays usable": {finished, [2]string{"ready", "failed"}},
	} {
		if got := a.states(want.id); got != want.states {
			t.Errorf("%s: got %v, want %v", name, got, want.states)
		}
	}
	if a.count(`app.cases WHERE failure_reason = $1`, failureReason) != 2 ||
		a.count(`app.audit_log WHERE action = 'case.failed'`) != 2 {
		t.Fatal("failed cases need a reason and an audit record")
	}
	a.wake() // the requeued job is waiting
}

func TestSweepWakesOnlyWhenWorkIsWaiting(t *testing.T) {
	a := newAPI(t)
	a.sweep()
	a.waker.calls.Wait()
	if len(a.wakes) != 0 {
		t.Fatal("woke the AI service with nothing to do")
	}
	a.job(a.session(), "queued", "queued", 0, nil) // its own wake is consumed
	a.sweep()
	a.wake()
}

func TestSweepDeletesExpiredSessionsAndOldAuditRecords(t *testing.T) {
	a := newAPI(t)
	old, current := a.session(), a.session()
	a.createCase(old)
	kept := a.createCase(current)
	a.exec(`UPDATE app.sessions SET expires_at = now() - interval '1 second' WHERE token_hash = $1`, hashToken(old))
	a.exec(`INSERT INTO app.audit_log (action, created_at) VALUES
		('old', now() - interval '31 days'), ('recent', now() - interval '29 days')`)

	got := a.sweep()
	if got.DeletedSessions != 1 || got.DeletedAuditRecords != 1 {
		t.Fatalf("got %+v", got)
	}
	if a.count(`app.audit_log WHERE action = 'case.expired' AND case_id IS NOT NULL AND session_id IS NOT NULL`) != 1 {
		t.Fatal("a case deleted with its session needs an audit record")
	}
	if a.count("app.cases") != 1 || a.count(`app.audit_log WHERE action = 'recent'`) != 1 {
		t.Fatal("deleted the wrong rows")
	}
	a.expect(http.StatusOK, "GET", kept, current, "", nil)
}

func TestTwoSweepsAtOnceHandleEachJobOnce(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	for i := range 20 {
		a.job(token, "extracting", "running", 2+i%2, -1)
	}
	results := make([]sweepResult, 4)
	var sweeps sync.WaitGroup
	for i := range results {
		sweeps.Go(func() {
			response := a.do("POST", "/internal/sweep", sweepSecret, "")
			if err := json.Unmarshal(response.Body.Bytes(), &results[i]); err != nil || response.Code != http.StatusOK {
				t.Errorf("got %d %s", response.Code, response.Body)
			}
		})
	}
	sweeps.Wait()
	var total sweepResult
	for _, result := range results {
		total.Requeued += result.Requeued
		total.Failed += result.Failed
	}
	if total.Requeued != 10 || total.Failed != 10 || a.count(`app.audit_log WHERE action = 'case.failed'`) != 10 {
		t.Fatalf("got %+v", total)
	}
}

func TestAFailedQuestionOrDraftLeavesTheCaseAndAddsAnEvent(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	for _, kind := range []string{"answer", "draft_letter"} {
		caseID := a.job(token, "checking", "running", 3, -1)
		a.exec(`UPDATE app.jobs SET kind = $2 WHERE case_id = $1`, caseID, kind)
		a.sweep()

		if got := a.states(caseID); got != [2]string{"checking", "failed"} {
			t.Errorf("%s: got %v", kind, got)
		}
		var list struct{ Events []contract.CaseEvent }
		a.expect(http.StatusOK, "GET", "/v1/cases/"+caseID+"/events", token, "", &list)
		if len(list.Events) != 1 || list.Events[0].Type != "error" || list.Events[0].Message == "" {
			t.Errorf("%s: got events %+v", kind, list.Events)
		}
	}
}

// waitForBlocked waits until that many connections are waiting for a lock.
func (a *testAPI) waitForBlocked(connections int) {
	a.t.Helper()
	for deadline := time.Now().Add(5 * time.Second); a.count(
		`pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'`) < connections; {
		if time.Now().After(deadline) {
			a.t.Fatalf("%d connections never blocked", connections)
		}
		time.Sleep(10 * time.Millisecond)
	}
}

// A held job row makes the sweep and the deletion overlap. With different lock
// orders, Postgres then ends one of them as a deadlock.
func TestSweepAndDeletionOfTheSameCaseDoNotDeadlock(t *testing.T) {
	a := newAPI(t)
	token := a.session()
	caseID := a.job(token, "extracting", "running", 3, -1)
	ctx := context.Background()
	holder, err := a.db.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = holder.Rollback(ctx) }()
	if _, err := holder.Exec(ctx, `SELECT FROM app.jobs WHERE case_id = $1 FOR UPDATE`, caseID); err != nil {
		t.Fatal(err)
	}

	var swept, deleted int
	var requests sync.WaitGroup
	requests.Go(func() { swept = a.do("POST", "/internal/sweep", sweepSecret, "").Code })
	a.waitForBlocked(1)
	requests.Go(func() { deleted = a.do("DELETE", "/v1/cases/"+caseID, token, "").Code })
	a.waitForBlocked(2)
	if err := holder.Rollback(ctx); err != nil {
		t.Fatal(err)
	}
	requests.Wait()
	if swept != http.StatusOK || deleted != http.StatusNoContent {
		t.Fatalf("sweep %d, delete %d", swept, deleted)
	}
}

func TestSweepWorksThroughABacklogInBatches(t *testing.T) {
	a := newAPI(t)
	defer func(batch int, reserve time.Duration) { sweepBatch, sweepReserve = batch, reserve }(sweepBatch, sweepReserve)
	sweepBatch = 2
	backlog := func() {
		for range 5 {
			a.createCase(a.session())
		}
		a.exec(`UPDATE app.sessions SET expires_at = now() - interval '1 second'`)
		a.exec(`INSERT INTO app.audit_log (action, created_at)
			SELECT 'old', now() - interval '31 days' FROM generate_series(1, 5)`)
	}

	// With no time to spare, each run does one batch and keeps it.
	sweepReserve = time.Hour
	backlog()
	for run, want := range []int64{2, 2, 1, 0} {
		if got := a.sweep(); got.DeletedSessions != want || got.DeletedAuditRecords != want {
			t.Fatalf("run %d: got %+v, want %d", run, got, want)
		}
	}

	// With time, one run clears it.
	sweepReserve = 0
	backlog()
	if got := a.sweep(); got.DeletedSessions != 5 || got.DeletedAuditRecords != 5 {
		t.Fatalf("got %+v", got)
	}
}

func TestTwoSweepsAtOnceDeleteEachExpiredSessionOnce(t *testing.T) {
	a := newAPI(t)
	defer func(batch int) { sweepBatch = batch }(sweepBatch)
	sweepBatch = 3
	for range 20 {
		a.createCase(a.session())
	}
	a.exec(`UPDATE app.sessions SET expires_at = now() - interval '1 second'`)

	codes := make(chan int, 4)
	var sweeps sync.WaitGroup
	for range 4 {
		sweeps.Go(func() { codes <- a.do("POST", "/internal/sweep", sweepSecret, "").Code })
	}
	sweeps.Wait()
	close(codes)
	for code := range codes {
		if code != http.StatusOK {
			t.Errorf("got %d", code)
		}
	}
	if a.count("app.sessions") != 0 || a.count(`app.audit_log WHERE action = 'case.expired'`) != 20 {
		t.Fatal("each case needs exactly one expiry record")
	}
}
