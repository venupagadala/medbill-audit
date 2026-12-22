package httpapi

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"net/http"
	"testing"
	"time"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

const unknownCase = "/v1/cases/00000000-0000-4000-8000-000000000000"

// Every route that works on cases, with a valid request for each.
var caseRoutes = []struct{ name, method, suffix, body string }{
	{"getCase", "GET", "", ""},
	{"updateCase", "PATCH", "", `{"deadline":"2027-01-31"}`},
	{"deleteCase", "DELETE", "", ""},
	{"retryCase", "POST", "/retry", ""},
	{"listCaseEvents", "GET", "/events", ""},
	{"getDocument", "GET", "/documents/bill", ""},
}

func TestCreateSessionStoresOnlyAHashOfARandomToken(t *testing.T) {
	a := newAPI(t)
	var session contract.Session
	a.expect(http.StatusCreated, "POST", "/v1/sessions", "", "", &session)

	random, err := base64.RawURLEncoding.DecodeString(session.Token)
	if err != nil || len(random) < 32 {
		t.Fatalf("token has %d random bytes: %v", len(random), err)
	}
	if session.Token == a.session() {
		t.Fatal("two sessions got the same token")
	}
	if lifetime := time.Until(session.ExpiresAt); lifetime < 167*time.Hour || lifetime > 169*time.Hour {
		t.Fatalf("expires in %s, want 7 days", lifetime)
	}
	var stored []byte
	var row string
	err = a.db.QueryRow(context.Background(),
		`SELECT token_hash, row_to_json(s)::text FROM app.sessions s ORDER BY created_at LIMIT 1`).Scan(&stored, &row)
	if err != nil {
		t.Fatal(err)
	}
	hash := sha256.Sum256([]byte(session.Token))
	if !bytes.Equal(stored, hash[:]) || bytes.Contains([]byte(row), []byte(session.Token)) {
		t.Fatalf("stored %s", row)
	}
}

func TestEveryCaseRouteNeedsAValidSession(t *testing.T) {
	a := newAPI(t)
	owner := a.session()
	path := a.createCase(owner)
	expired := a.session()
	a.exec(`UPDATE app.sessions SET expires_at = now() WHERE token_hash = $1`, hashToken(expired))

	requests := [][3]string{{"GET", "/v1/cases", ""}, {"POST", "/v1/cases", `{"sampleId":"er-001"}`}}
	for _, route := range caseRoutes {
		requests = append(requests, [3]string{route.method, path + route.suffix, route.body})
	}
	for _, request := range requests {
		for name, token := range map[string]string{"none": "", "unknown": "nonsense", "expired": expired} {
			response := a.do(request[0], request[1], token, request[2])
			if response.Code != http.StatusUnauthorized {
				t.Errorf("%s %s with %s token: got %d %s", request[0], request[1], name, response.Code, response.Body)
			}
		}
	}
	a.expect(http.StatusOK, "GET", path, owner, "", nil)
}

// Another session's case, a deleted case and one that never existed must look the same.
func TestAnotherSessionsCaseIsNotFoundOnEveryRoute(t *testing.T) {
	a := newAPI(t)
	owner, stranger := a.session(), a.session()
	path := a.createCase(owner)
	deleted := a.createCase(owner)
	a.expect(http.StatusNoContent, "DELETE", deleted, owner, "", nil)
	a.exec(`INSERT INTO app.case_events (case_id, type, message) SELECT id, 'step', 'Reading' FROM app.cases`)

	for _, route := range caseRoutes {
		t.Run(route.name, func(t *testing.T) {
			missing := a.do(route.method, unknownCase+route.suffix, stranger, route.body)
			if missing.Code != http.StatusNotFound {
				t.Fatalf("unknown case: got %d %s", missing.Code, missing.Body)
			}
			for name, request := range map[string]struct{ path, token string }{
				"another session's case": {path, stranger},
				"deleted case":           {deleted, owner},
			} {
				got := a.do(route.method, request.path+route.suffix, request.token, route.body)
				if got.Code != missing.Code || got.Body.String() != missing.Body.String() {
					t.Errorf("%s: got %d %s", name, got.Code, got.Body)
				}
			}
		})
	}

	t.Run("a status change that would be refused is still not found", func(t *testing.T) {
		a.expect(http.StatusNotFound, "PATCH", path, stranger, `{"status":"closed"}`, nil)
	})
	t.Run("listCases shows only the session's own cases", func(t *testing.T) {
		response := a.do("GET", "/v1/cases", stranger, "")
		if response.Body.String() != "{\"cases\":[]}\n" {
			t.Fatalf("got %d %s", response.Code, response.Body)
		}
	})
	if a.count("app.cases WHERE deadline IS NULL") != 1 {
		t.Fatal("the stranger changed the case")
	}
}
