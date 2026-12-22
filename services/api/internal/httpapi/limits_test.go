package httpapi

import (
	"bytes"
	"crypto/sha256"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"strings"
	"testing"
	"time"
)

// limited returns the API with the limits on, as a hosted one has them.
func limited(t *testing.T, limits SessionLimits) *testAPI {
	a := newAPI(t)
	a.config.Sessions = limits
	a.handler = New(a.config)
	return a
}

func (a *testAPI) newSession(remoteAddr, cloudflare string, headers ...string) int {
	request := httptest.NewRequest("POST", "/v1/sessions", nil)
	request.RemoteAddr = remoteAddr
	if cloudflare != "" {
		request.Header.Set("CF-Connecting-IP", cloudflare)
	}
	for i := 0; i < len(headers); i += 2 {
		request.Header.Set(headers[i], headers[i+1])
	}
	response := httptest.NewRecorder()
	a.handler.ServeHTTP(response, request)
	return response.Code
}

func TestEachVisitorHasASessionLimit(t *testing.T) {
	a := limited(t, SessionLimits{PerVisitorHourly: 2, TotalDaily: 100, BehindCloudflare: true})
	const proxy = "10.0.0.1:5000"
	for range 2 {
		if got := a.newSession(proxy, "203.0.113.7"); got != http.StatusCreated {
			t.Fatalf("got %d", got)
		}
	}
	// Headers that a caller controls must not make them someone else.
	for _, header := range []string{"X-Forwarded-For", "True-Client-IP", "X-Real-IP", "Forwarded"} {
		if got := a.newSession(proxy, "203.0.113.7", header, "198.51.100.99"); got != http.StatusTooManyRequests {
			t.Fatalf("with a forged %s: got %d", header, got)
		}
	}
	if got := a.newSession(proxy, "203.0.113.8"); got != http.StatusCreated {
		t.Fatalf("another visitor: got %d", got)
	}
	if count := a.count("app.sessions"); count != 3 {
		t.Fatalf("%d sessions saved, want 3", count)
	}
}

func TestWithoutCloudflareItsHeaderIsIgnored(t *testing.T) {
	a := limited(t, SessionLimits{PerVisitorHourly: 1, TotalDaily: 100})
	a.newSession("203.0.113.7:5000", "198.51.100.1")
	if got := a.newSession("203.0.113.7:5001", "198.51.100.2"); got != http.StatusTooManyRequests {
		t.Fatalf("got %d", got)
	}
}

// One visitor usually has a whole /64 of IPv6 addresses to choose from.
func TestAnIPv6NetworkIsOneVisitor(t *testing.T) {
	a := limited(t, SessionLimits{PerVisitorHourly: 1, TotalDaily: 100, BehindCloudflare: true})
	a.newSession("10.0.0.1:5000", "2001:db8:1:2::1")
	if got := a.newSession("10.0.0.1:5000", "2001:db8:1:2:ffff::9"); got != http.StatusTooManyRequests {
		t.Fatalf("got %d", got)
	}
	if got := a.newSession("10.0.0.1:5000", "2001:db8:1:3::1"); got != http.StatusCreated {
		t.Fatalf("another network: got %d", got)
	}
}

func TestSessionsAreLimitedInTotalEvenAfterARestart(t *testing.T) {
	a := limited(t, SessionLimits{PerVisitorHourly: 100, TotalDaily: 3, BehindCloudflare: true})
	done := make(chan int)
	for i := range 8 {
		go func() { done <- a.newSession("10.0.0.1:5000", "203.0.113."+string(rune('1'+i))) }()
	}
	created := 0
	for range 8 {
		if <-done == http.StatusCreated {
			created++
		}
	}
	if created != 3 {
		t.Fatalf("%d sessions created at once, want 3", created)
	}
	a.handler = New(a.config)
	if got := a.newSession("10.0.0.1:5000", "203.0.113.50"); got != http.StatusTooManyRequests {
		t.Fatalf("after a restart: got %d", got)
	}
	a.exec(`UPDATE app.sessions SET created_at = now() - interval '25 hours'`)
	if got := a.newSession("10.0.0.1:5000", "203.0.113.50"); got != http.StatusCreated {
		t.Fatalf("a day later: got %d", got)
	}
}

func TestAVisitorsLimitEndsAfterAnHourAndOnlyAKeyedHashIsKept(t *testing.T) {
	limiter := newVisitorLimiter(1)
	now := time.Now()
	limiter.now = func() time.Time { return now }
	address := netip.MustParseAddr("203.0.113.7")
	release, ok := limiter.reserve(address)
	if _, again := limiter.reserve(address); !ok || again || release == nil {
		t.Fatal("want one session in the hour")
	}
	for key := range limiter.visitors {
		if key == sha256.Sum256([]byte(address.String())) || bytes.Contains(key[:], address.AsSlice()) {
			t.Fatal("the address can be read back from what is kept")
		}
	}
	if newVisitorLimiter(1).hash(address) == limiter.hash(address) {
		t.Fatal("the hash does not depend on a secret key")
	}
	now = now.Add(time.Hour)
	if _, ok := limiter.reserve(address); !ok || len(limiter.visitors) != 1 {
		t.Fatalf("want the old visit forgotten, %d kept", len(limiter.visitors))
	}
}

// Without the header all visitors share the proxy's address, which the owner must hear of.
func TestAMissingCloudflareHeaderIsLogged(t *testing.T) {
	a := limited(t, SessionLimits{PerVisitorHourly: 5, TotalDaily: 100, BehindCloudflare: true})
	a.newSession("10.0.0.1:5000", "203.0.113.7")
	if strings.Contains(a.logs.String(), "no client address header") {
		t.Fatal("warned although the header was there")
	}
	a.newSession("10.0.0.1:5000", "")
	if !strings.Contains(a.logs.String(), "no client address header") {
		t.Fatalf("not warned: %s", a.logs)
	}
}
