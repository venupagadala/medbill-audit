package httpapi

import (
	"bytes"
	"crypto/sha256"
	"fmt"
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

// A limiter with the hosted limits and a clock that the test moves.
func testLimiter(limits SessionLimits) (*visitorLimiter, *time.Time) {
	limiter := newVisitorLimiter(limits)
	now := time.Now()
	limiter.now = func() time.Time { return now }
	return limiter, &now
}

// reserveAll asks for n sessions and returns how many were given.
func reserveAll(limiter *visitorLimiter, n int, address string) (given int) {
	for range n {
		if _, ok := limiter.reserve(netip.MustParseAddr(address)); ok {
			given++
		}
	}
	return given
}

func TestAVisitorsLimitEndsAfterAnHourAndOnlyAKeyedHashIsKept(t *testing.T) {
	limits := SessionLimits{PerVisitorHourly: 1, PerVisitorDaily: 5}
	limiter, now := testLimiter(limits)
	address := netip.MustParseAddr("203.0.113.7")
	if got := reserveAll(limiter, 2, address.String()); got != 1 {
		t.Fatalf("%d sessions in the hour, want 1", got)
	}
	for key := range limiter.visitors {
		if key == sha256.Sum256(address.AsSlice()) || bytes.Contains(key[:], address.AsSlice()) {
			t.Fatal("the address can be read back from what is kept")
		}
	}
	other, _ := testLimiter(limits)
	if other.hash(address, 32) == limiter.hash(address, 32) {
		t.Fatal("the hash does not depend on a secret key")
	}
	*now = now.Add(time.Hour)
	if got := reserveAll(limiter, 1, address.String()); got != 1 {
		t.Fatal("want a session after an hour")
	}
}

// Otherwise one visitor, coming back every hour, uses up everyone's sessions for the day.
func TestAVisitorHasADailyLimitFarBelowTheTotal(t *testing.T) {
	limiter, now := testLimiter(SessionLimits{PerVisitorHourly: 10, PerVisitorDaily: 20})
	given := 0
	for range 23 {
		given += reserveAll(limiter, 15, "203.0.113.7")
		*now = now.Add(time.Hour)
	}
	if given != 20 {
		t.Fatalf("%d sessions in 23 hours, want 20", given)
	}
	*now = now.Add(2 * time.Hour)
	if got := reserveAll(limiter, 1, "203.0.113.7"); got != 1 {
		t.Fatal("want a session the next day")
	}
	*now = now.Add(48 * time.Hour)
	reserveAll(limiter, 1, "203.0.113.8")
	if len(limiter.visitors) != 1 {
		t.Fatalf("want old visitors forgotten, %d kept", len(limiter.visitors))
	}
}

// An IPv6 /48 holds 65,536 of the /64 networks that each count as one visitor.
func TestAnIPv6SiteHasAWiderDailyLimit(t *testing.T) {
	limiter, _ := testLimiter(SessionLimits{PerVisitorHourly: 10, PerVisitorDaily: 20, PerSiteDaily: 40})
	given := 0
	for i := range 30 {
		given += reserveAll(limiter, 10, fmt.Sprintf("2001:db8:1:%x::", i))
	}
	if given != 40 {
		t.Fatalf("%d sessions from one /48, want 40", given)
	}
	// Another site, and IPv4 addresses that are numerically near, are not held back.
	for _, address := range []string{"2001:db8:2::", "203.0.113.7", "203.0.113.8"} {
		if got := reserveAll(limiter, 10, address); got != 10 {
			t.Fatalf("%s: %d sessions, want 10", address, got)
		}
	}
}

// A request that is refused, by any limit, must not be remembered or memory would grow.
func TestRefusedAndReleasedSessionsAreNotKept(t *testing.T) {
	limiter, _ := testLimiter(SessionLimits{PerVisitorHourly: 10, PerVisitorDaily: 20, PerSiteDaily: 1})
	release, _ := limiter.reserve(netip.MustParseAddr("2001:db8:1:1::"))
	reserveAll(limiter, 5, "2001:db8:1:2::")
	if len(limiter.visitors) != 2 { // the first network and its site
		t.Fatalf("%d entries kept, want 2", len(limiter.visitors))
	}
	release()
	if len(limiter.visitors) != 0 || reserveAll(limiter, 1, "2001:db8:1:2::") != 1 {
		t.Fatal("a released session still counts")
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
