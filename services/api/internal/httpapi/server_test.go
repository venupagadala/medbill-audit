package httpapi

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync"
	"testing"
	"testing/fstest"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
	"github.com/venupagadala/medbill-audit/services/api/internal/testdb"
)

const (
	samplesDir  = "../../../../data/samples"
	webOrigin   = "http://web.example"
	wakeSecret  = "test-wake-secret-0123456789abcdef"
	sweepSecret = "test-sweep-secret-0123456789abcdef"
)

// logBuffer collects log output from several goroutines.
type logBuffer struct {
	mu     sync.Mutex
	buffer bytes.Buffer
}

func (b *logBuffer) Write(p []byte) (int, error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.buffer.Write(p)
}

func (b *logBuffer) String() string {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.buffer.String()
}

type wakeCall struct{ method, path, authorization, body string }

type testAPI struct {
	t       *testing.T
	handler http.Handler
	db      *pgxpool.Pool
	logs    *logBuffer
	wakes   chan wakeCall
	waker   *Waker
	samples []Sample // shared with the handlers
	results *results // the first sample's, taken out of samples
	config  Config   // what handler was built with
}

// newAPI serves the real handlers over a fresh database and a fake AI service.
// Its samples have no results saved in advance, so creating a case queues a job.
// ai, if given, decides how the fake answers a wake-up call.
func newAPI(t *testing.T, ai ...http.HandlerFunc) *testAPI {
	t.Helper()
	db, err := pgxpool.New(context.Background(), testdb.New(t))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(db.Close)

	a := &testAPI{t: t, db: db, logs: &logBuffer{}, wakes: make(chan wakeCall, 100)}
	fake := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		a.wakes <- wakeCall{r.Method, r.URL.Path, r.Header.Get("Authorization"), string(body)}
		for _, handle := range ai {
			handle(w, r)
		}
	}))
	t.Cleanup(fake.Close)

	log := slog.New(slog.NewJSONHandler(a.logs, nil))
	a.waker = NewWaker(fake.URL, wakeSecret, log)
	t.Cleanup(a.waker.Close)

	root, err := os.OpenRoot(samplesDir)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = root.Close() })
	samples, err := LoadSamples(root.FS())
	if err != nil {
		t.Fatal(err)
	}
	a.samples, a.results = samples, samples[0].results
	for i := range samples {
		samples[i].results = nil
	}
	a.config = Config{
		DB: db, Samples: samples, Documents: root.FS(), WebOrigin: webOrigin,
		SweepSecret: sweepSecret, Waker: a.waker, Log: log,
	}
	a.handler = New(a.config)
	return a
}

func (a *testAPI) do(method, path, token, body string) *httptest.ResponseRecorder {
	request := httptest.NewRequest(method, path, strings.NewReader(body))
	if token != "" {
		request.Header.Set("Authorization", "Bearer "+token)
	}
	response := httptest.NewRecorder()
	a.handler.ServeHTTP(response, request)
	return response
}

// expect makes a request, checks its status and decodes the body into `into`.
func (a *testAPI) expect(status int, method, path, token, body string, into any) {
	a.t.Helper()
	response := a.do(method, path, token, body)
	if response.Code != status {
		a.t.Fatalf("%s %s: got %d %s, want %d", method, path, response.Code, response.Body, status)
	}
	if into != nil {
		if err := json.Unmarshal(response.Body.Bytes(), into); err != nil {
			a.t.Fatal(err)
		}
	}
}

func (a *testAPI) session() string {
	a.t.Helper()
	var session contract.Session
	a.expect(http.StatusCreated, "POST", "/v1/sessions", "", "", &session)
	return session.Token
}

// createCase returns the new case's path.
func (a *testAPI) createCase(token string) string {
	a.t.Helper()
	var created contract.Case
	a.expect(http.StatusCreated, "POST", "/v1/cases", token, `{"sampleId":"er-001"}`, &created)
	return "/v1/cases/" + created.Id.String()
}

func (a *testAPI) exec(sql string, args ...any) {
	a.t.Helper()
	if _, err := a.db.Exec(context.Background(), sql, args...); err != nil {
		a.t.Fatal(err)
	}
}

func (a *testAPI) count(from string, args ...any) (count int) {
	a.t.Helper()
	if err := a.db.QueryRow(context.Background(), "SELECT count(*) FROM "+from, args...).Scan(&count); err != nil {
		a.t.Fatal(err)
	}
	return count
}

func (a *testAPI) wake() wakeCall {
	a.t.Helper()
	select {
	case call := <-a.wakes:
		return call
	case <-time.After(5 * time.Second):
		a.t.Fatal("the AI service was not woken")
		return wakeCall{}
	}
}

func TestHealthAndSamplesNeedNoSession(t *testing.T) {
	a := newAPI(t)
	for path, want := range map[string]string{"/healthz": `{"status":"ok"}`, "/v1/samples": `"id":"er-001"`} {
		response := a.do("GET", path, "", "")
		if response.Code != http.StatusOK || !strings.Contains(response.Body.String(), want) {
			t.Fatalf("%s: got %d %s", path, response.Code, response.Body)
		}
	}
}

func TestLoadSamplesFails(t *testing.T) {
	sample := &fstest.MapFile{Data: []byte(`{"id":"x","hasEob":true}`)}
	pdf := &fstest.MapFile{Data: []byte("<< /Type /Page >>")}
	tests := map[string]fstest.MapFS{
		"when there are none":     {},
		"when a file is not JSON": {"x/sample.json": {Data: []byte("{")}},
		"when results are incomplete": {"x/sample.json": {Data: []byte(`{"id":"x"}`)}, "x/bill.pdf": pdf,
			"x/results.json": {Data: []byte(`{"status":"ready","extractions":[{"kind":"bill"}]}`)}},
		"when a PDF is missing":   {"x/sample.json": sample, "x/bill.pdf": pdf},
		"when a PDF has no pages": {"x/sample.json": sample, "x/bill.pdf": pdf, "x/eob.pdf": {Data: []byte("/Type /Pages")}},
	}
	for name, dir := range tests {
		t.Run(name, func(t *testing.T) {
			if _, err := LoadSamples(dir); err == nil {
				t.Fatal("want an error")
			}
		})
	}
}

func TestARequestGivesUpWhenTheDatabaseIsStuck(t *testing.T) {
	a := newAPI(t)
	defer func(limit time.Duration) { requestTimeout = limit }(requestTimeout)
	requestTimeout = 200 * time.Millisecond
	// With every connection busy, the request waits for one.
	for range a.db.Config().MaxConns {
		conn, err := a.db.Acquire(context.Background())
		if err != nil {
			t.Fatal(err)
		}
		defer conn.Release()
	}
	status := make(chan int, 1)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go func() {
		response := httptest.NewRecorder()
		a.handler.ServeHTTP(response, httptest.NewRequestWithContext(ctx, "POST", "/v1/sessions", nil))
		status <- response.Code
	}()
	select {
	case got := <-status:
		if got != http.StatusInternalServerError {
			t.Fatalf("got %d", got)
		}
		if !strings.Contains(a.logs.String(), `"route":"POST /v1/sessions"`) {
			t.Fatalf("the route was not logged: %s", a.logs.String())
		}
	case <-time.After(5 * time.Second):
		t.Fatal("the request never gave up")
	}
}

func TestAPanicIsLoggedByTypeAndRouteOnly(t *testing.T) {
	logs := &logBuffer{}
	s := &Server{Config: Config{Log: slog.New(slog.NewJSONHandler(logs, nil))}}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /boom/{id}", func(http.ResponseWriter, *http.Request) { panic("MARKER-VALUE") })
	response := httptest.NewRecorder()
	request := httptest.NewRequest("GET", "/boom/MARKER-PATH", nil)
	s.guard(mux).ServeHTTP(response, request)

	if response.Code != http.StatusInternalServerError || !strings.Contains(response.Body.String(), `"code":"internal"`) {
		t.Fatalf("got %d %s", response.Code, response.Body)
	}
	got := logs.String()
	for _, want := range []string{`"panic_type":"string"`, `"route":"GET /boom/{id}"`, `"status":500`} {
		if !strings.Contains(got, want) {
			t.Errorf("the logs lack %s: %s", want, got)
		}
	}
	if strings.Contains(got, "MARKER") || strings.Contains(got, request.RemoteAddr) {
		t.Errorf("the logs say too much: %s", got)
	}
}

func TestOnlyKnownMethodsAreLogged(t *testing.T) {
	a := newAPI(t)
	a.do("MARKERMETHOD", "/healthz", "", "")
	if logs := a.logs.String(); strings.Contains(logs, "MARKER") || !strings.Contains(logs, `"method":"other"`) {
		t.Fatalf("got %s", logs)
	}
}

func TestUnknownRoutesAndWrongMethodsAnswerInJSON(t *testing.T) {
	a := newAPI(t)
	for _, tt := range []struct {
		method, path, code, allow string
		status                    int
	}{
		{"GET", "/v1/nothing", "not_found", "", http.StatusNotFound},
		{"PUT", "/v1/cases", "method_not_allowed", "GET, HEAD, POST", http.StatusMethodNotAllowed},
		{"GET", "/internal/sweep", "method_not_allowed", "POST", http.StatusMethodNotAllowed},
	} {
		response := a.do(tt.method, tt.path, "", "")
		var body contract.Error
		if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil ||
			response.Code != tt.status || body.Code != tt.code || response.Header().Get("Allow") != tt.allow {
			t.Errorf("%s %s: got %d %s %q", tt.method, tt.path, response.Code, response.Body, response.Header().Get("Allow"))
		}
	}
}

func TestAnswersSayWhichCommitIsRunning(t *testing.T) {
	a := newAPI(t)
	if got := a.do("GET", "/healthz", "", "").Header().Get("X-Commit"); got != "" {
		t.Fatalf("without a commit: got %q", got)
	}
	a.config.Commit = "0123abc"
	a.handler = New(a.config)
	if got := a.do("GET", "/healthz", "", "").Header().Get("X-Commit"); got != "0123abc" {
		t.Fatalf("got %q", got)
	}
}
