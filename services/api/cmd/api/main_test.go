package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/venupagadala/medbill-audit/services/api/internal/httpapi"
	"github.com/venupagadala/medbill-audit/services/api/internal/testdb"
)

func validEnv() map[string]string {
	return map[string]string{
		"DATABASE_URL":   "postgres://localhost:1/none",
		"WEB_ORIGIN":     "http://localhost:3000",
		"AI_URL":         "http://127.0.0.1:8081",
		"AI_WAKE_SECRET": "test-wake-secret-0123456789abcdef",
		"SWEEP_SECRET":   "test-sweep-secret-0123456789abcdef",
		"SAMPLES_DIR":    "../../../../data/samples",
		"PORT":           "0",
	}
}

func TestRefusesToStartWithoutItsSettings(t *testing.T) {
	bad := map[string][]string{
		"DATABASE_URL":   {"", "postgres://user:hunter2@host:port/db"},
		"WEB_ORIGIN":     {"", "*", "http://web.example/", "web.example"},
		"AI_URL":         {"", "ftp://ai.example"},
		"AI_WAKE_SECRET": {"", "short-secret"},
		"SWEEP_SECRET":   {"", "short-secret"},
	}
	for name, values := range bad {
		for _, value := range values {
			t.Run(name+"="+value, func(t *testing.T) {
				for key, valid := range validEnv() {
					t.Setenv(key, valid)
				}
				t.Setenv(name, value)
				failed := make(chan error, 1)
				go func() { failed <- run(slog.New(slog.DiscardHandler)) }()
				select {
				case err := <-failed:
					if err == nil || !strings.Contains(err.Error(), name) {
						t.Fatalf("got %v", err)
					}
					if value != "" && len(value) > 1 && name != "WEB_ORIGIN" && name != "AI_URL" &&
						strings.Contains(err.Error(), value) {
						t.Fatalf("the error quotes the value: %v", err)
					}
				case <-time.After(5 * time.Second):
					t.Fatal("the service started")
				}
			})
		}
	}
}

func TestDatabaseStatementsHaveATimeLimit(t *testing.T) {
	config, err := poolConfig(testdb.New(t))
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	db, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var limit string
	if err := db.QueryRow(ctx, `SHOW statement_timeout`).Scan(&limit); err != nil || limit != "5s" {
		t.Fatalf("got %q %v", limit, err)
	}
}

func TestShutdownKeepsToItsLimit(t *testing.T) {
	stuck, started := make(chan struct{}), make(chan struct{})
	defer close(stuck)
	server := &http.Server{Handler: http.HandlerFunc(func(http.ResponseWriter, *http.Request) {
		close(started)
		<-stuck
	})}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	go func() { _ = server.Serve(listener) }()
	requestEnded := make(chan struct{})
	go func() {
		if response, err := http.Get("http://" + listener.Addr().String()); err == nil {
			_ = response.Body.Close()
		}
		close(requestEnded)
	}()
	<-started

	done := make(chan struct{})
	go func() {
		// Releasing the database waits for connections the stuck request holds.
		shutdown(server, func() { <-stuck }, 100*time.Millisecond, slog.New(slog.DiscardHandler))
		close(done)
	}()
	for name, ended := range map[string]chan struct{}{"shutdown": done, "the stuck request's connection": requestEnded} {
		select {
		case <-ended:
		case <-time.After(5 * time.Second):
			t.Fatal(name + " did not end")
		}
	}
}

func TestHostedAddressesNeedHTTPSAndRealSecrets(t *testing.T) {
	hosted := map[string]string{
		"DATABASE_URL": "postgres://db.example/medbill?sslmode=verify-full&sslrootcert=system",
		"WEB_ORIGIN":   "https://web.example",
		"AI_URL":       "https://ai.example",
	}
	tests := []struct {
		name, variable, value, refused string
	}{
		{"all local with placeholders", "", "", ""},
		{"hosted with real secrets", "hosted", "", ""},
		{"http web origin", "WEB_ORIGIN", "http://web.example", "WEB_ORIGIN"},
		{"http AI service", "AI_URL", "http://ai.example", "AI_URL"},
		{"placeholder with a hosted database", "DATABASE_URL", hosted["DATABASE_URL"], "placeholder"},
		{"placeholder with a second, hosted database host", "DATABASE_URL",
			"postgres://localhost,db.example/medbill?sslmode=verify-full&sslrootcert=system", "placeholder"},
		{"placeholder with a hosted web origin", "WEB_ORIGIN", hosted["WEB_ORIGIN"], "placeholder"},
		{"placeholder with a hosted AI service", "AI_URL", hosted["AI_URL"], "placeholder"},
		{"hosted database with TLS off", "DATABASE_URL", "postgres://db.example/medbill?sslmode=disable", "sslmode"},
		{"hosted database with TLS optional", "DATABASE_URL", "postgres://db.example/medbill", "sslmode"},
		{"hosted database tried without TLS first", "DATABASE_URL", "postgres://db.example/medbill?sslmode=allow", "sslmode"},
		{"second database host with TLS off", "DATABASE_URL", "postgres://localhost,db.example/medbill", "sslmode"},
		{"hosted database without a certificate check", "DATABASE_URL", "postgres://db.example/medbill?sslmode=require", "verify-full"},
		{"hosted database without a host name check", "DATABASE_URL", "postgres://db.example/medbill?sslmode=verify-ca", "verify-full"},
		{"one secret for both", "SWEEP_SECRET", publishedSecrets[0], "different"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			env := validEnv()
			env["AI_WAKE_SECRET"], env["SWEEP_SECRET"] = publishedSecrets[0], publishedSecrets[1]
			switch tt.variable {
			case "":
			case "hosted":
				env = validEnv()
				for name, value := range hosted {
					env[name] = value
				}
			default:
				env[tt.variable] = tt.value
			}
			config, err := poolConfig(env["DATABASE_URL"])
			if err != nil {
				t.Fatal(err)
			}
			hosted, err := checkSettings(env, config.ConnConfig)
			if err == nil && hosted != (tt.variable == "hosted") {
				t.Fatalf("hosted = %v", hosted)
			}
			if (tt.refused == "" && err != nil) || (tt.refused != "" && (err == nil || !strings.Contains(err.Error(), tt.refused))) {
				t.Fatalf("got %v", err)
			}
		})
	}
}

// The local commands must use exactly the values that hosted settings refuse.
func TestThePublishedPlaceholdersAreTheOnesRefused(t *testing.T) {
	for _, file := range []string{"../../../../.env.example", "../../../../Makefile", "../../../../apps/web/playwright.config.ts"} {
		data, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		for _, secret := range publishedSecrets {
			if !strings.Contains(string(data), secret) {
				t.Errorf("%s does not use %s", file, secret)
			}
		}
	}
}

// Drives the built service from a new session to a deleted case.
func TestRunningServiceFromSessionToDeletedCase(t *testing.T) {
	databaseURL := testdb.New(t)
	woken := make(chan string, 10)
	ai := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
		woken <- r.URL.Path
	}))
	t.Cleanup(ai.Close)

	binary := filepath.Join(t.TempDir(), "api")
	if out, err := exec.Command("go", "build", "-o", binary, ".").CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	address := listener.Addr().String()
	_ = listener.Close()
	env := validEnv()
	env["DATABASE_URL"], env["AI_URL"] = databaseURL, ai.URL
	// Without results saved in advance, a case needs the AI service.
	samples := t.TempDir()
	if err := os.CopyFS(samples, os.DirFS(env["SAMPLES_DIR"])); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(filepath.Join(samples, "er-001", "results.json")); err != nil {
		t.Fatal(err)
	}
	env["SAMPLES_DIR"] = samples
	_, env["PORT"], _ = net.SplitHostPort(address)

	var logs bytes.Buffer
	service := exec.Command(binary)
	service.Stdout, service.Stderr = &logs, &logs
	service.Env = os.Environ()
	for key, value := range env {
		service.Env = append(service.Env, key+"="+value)
	}
	if err := service.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = service.Process.Kill() })

	base, token := "http://"+address, ""
	call := func(want int, method, path, body string) []byte {
		t.Helper()
		request, err := http.NewRequest(method, base+path, strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		if token != "" {
			request.Header.Set("Authorization", "Bearer "+token)
		}
		response, err := http.DefaultClient.Do(request)
		if err != nil {
			t.Fatal(err)
		}
		defer func() { _ = response.Body.Close() }()
		data, err := io.ReadAll(response.Body)
		if err != nil || response.StatusCode != want {
			t.Fatalf("%s %s: got %d %s %v", method, path, response.StatusCode, data, err)
		}
		return data
	}
	for deadline := time.Now().Add(20 * time.Second); ; time.Sleep(20 * time.Millisecond) {
		if response, err := http.Get(base + "/healthz"); err == nil {
			_ = response.Body.Close()
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("the service did not start: %s", logs.String())
		}
	}

	var session struct{ Token string }
	var created struct{ Id string }
	if err := json.Unmarshal(call(http.StatusCreated, "POST", "/v1/sessions", ""), &session); err != nil {
		t.Fatal(err)
	}
	token = session.Token
	if err := json.Unmarshal(call(http.StatusCreated, "POST", "/v1/cases", `{"sampleId":"er-001"}`), &created); err != nil {
		t.Fatal(err)
	}
	select {
	case path := <-woken:
		if path != "/internal/wake" {
			t.Fatal(path)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("the AI service was not woken")
	}
	path := "/v1/cases/" + created.Id
	call(http.StatusOK, "GET", "/v1/cases", "")
	call(http.StatusOK, "GET", path, "")
	call(http.StatusOK, "GET", path+"/events", "")
	if !bytes.HasPrefix(call(http.StatusOK, "GET", path+"/documents/bill", ""), []byte("%PDF")) {
		t.Fatal("not a PDF")
	}
	call(http.StatusOK, "PATCH", path, `{"deadline":"2027-01-31"}`)
	call(http.StatusNoContent, "DELETE", path, "")
	call(http.StatusNotFound, "GET", path, "")

	if err := service.Process.Signal(syscall.SIGTERM); err != nil {
		t.Fatal(err)
	}
	if err := service.Wait(); err != nil {
		t.Fatalf("shutdown: %v: %s", err, logs.String())
	}
	for _, secret := range []string{token, env["AI_WAKE_SECRET"], env["SWEEP_SECRET"], "Example Valley"} {
		if strings.Contains(logs.String(), secret) {
			t.Errorf("the logs contain %q: %s", secret, logs.String())
		}
	}
}

// Local tests create many sessions from one address; a hosted service must not let anyone.
func TestSessionsAreLimitedWhenHosted(t *testing.T) {
	t.Setenv("RENDER", "")
	if got := sessionLimits(false); got != (httpapi.SessionLimits{}) {
		t.Fatalf("local: got %+v", got)
	}
	want := httpapi.SessionLimits{PerVisitorHourly: 10, PerVisitorDaily: 20, PerSiteDaily: 40, TotalDaily: 200}
	if got := sessionLimits(true); got != want {
		t.Fatalf("hosted elsewhere: got %+v", got)
	}
	t.Setenv("RENDER", "true")
	want.BehindCloudflare = true
	if got := sessionLimits(true); got != want {
		t.Fatalf("hosted on Render: got %+v", got)
	}
}

// The owner's address differs from the service's only in the user name and password.
func TestAHostedAPIRefusesToStartAsTheOwner(t *testing.T) {
	env := validEnv()
	env["DATABASE_URL"] = testdb.New(t)
	env["WEB_ORIGIN"], env["AI_URL"] = "https://web.example", "https://ai.example"
	for key, value := range env {
		t.Setenv(key, value)
	}
	failed := make(chan error, 1)
	go func() { failed <- run(slog.New(slog.DiscardHandler)) }()
	select {
	case err := <-failed:
		if !errors.Is(err, httpapi.ErrLogin) {
			t.Fatalf("got %v", err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("the service started")
	}
}
