package httpapi

import (
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"net"
	"net/http"
	"net/netip"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

// SessionLimits bounds how many new sessions are accepted. Zero means no limit.
type SessionLimits struct {
	PerVisitorHourly int
	PerVisitorDaily  int
	PerSiteDaily     int // one IPv6 /48, which holds 65,536 visitors' networks
	TotalDaily       int
	// Set only where every request comes through Cloudflare, as on Render. It sets
	// CF-Connecting-IP itself; anywhere else a caller could write it.
	BehindCloudflare bool
}

// Any number that no other advisory lock uses.
const sessionLockKey = 4_716_001

// A visitor is one IPv4 address or one IPv6 /64; a site is one IPv6 /48.
const (
	visitorBits = 64
	siteBits    = 48
)

// visitorLimiter counts the last day's sessions of each visitor and each IPv6
// site. It is kept in memory only, under a hash keyed with a secret that dies
// with the process, so no address can be read from it or from the database.
//
// A restart, and each sleep of a free service, forgets these counts. Only the
// total, counted from the database, still holds: a caller who waits for restarts,
// or has many addresses, can still use it up for everyone.
type visitorLimiter struct {
	limits SessionLimits
	key    [32]byte
	now    func() time.Time

	mu       sync.Mutex
	visitors map[[32]byte][]time.Time // one entry for each visitor and each site
}

func newVisitorLimiter(limits SessionLimits) *visitorLimiter {
	l := &visitorLimiter{limits: limits, now: time.Now, visitors: map[[32]byte][]time.Time{}}
	_, _ = rand.Read(l.key[:]) // never fails
	return l
}

// hash also covers the length of the prefix, so that a /48 is never mistaken for
// the /64 that begins at the same address.
func (l *visitorLimiter) hash(address netip.Addr, bits int) (sum [32]byte) {
	mac := hmac.New(sha256.New, l.key[:])
	mac.Write(address.AsSlice())
	mac.Write([]byte{byte(bits)})
	copy(sum[:], mac.Sum(nil))
	return sum
}

// reserve counts one more session for the address, unless it or its site has had
// its share. release takes the count back, for a session that was not made.
// Refused requests are not kept, so the total limit bounds what is.
func (l *visitorLimiter) reserve(address netip.Addr) (release func(), ok bool) {
	visitor := l.hash(address, visitorBits)
	keys := [][32]byte{visitor}
	if address.Is6() && l.limits.PerSiteDaily > 0 {
		site, _ := address.Prefix(siteBits)
		keys = append(keys, l.hash(site.Addr(), siteBits))
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	now := l.now()
	// The total limit keeps this small enough to look through every time.
	for key, times := range l.visitors {
		for len(times) > 0 && now.Sub(times[0]) >= 24*time.Hour {
			times = times[1:]
		}
		if len(times) == 0 {
			delete(l.visitors, key)
		} else {
			l.visitors[key] = times
		}
	}
	lastHour := 0
	for _, at := range l.visitors[visitor] {
		if now.Sub(at) < time.Hour {
			lastHour++
		}
	}
	if reached(lastHour, l.limits.PerVisitorHourly) ||
		reached(len(l.visitors[visitor]), l.limits.PerVisitorDaily) ||
		(len(keys) > 1 && reached(len(l.visitors[keys[1]]), l.limits.PerSiteDaily)) {
		return nil, false
	}
	for _, key := range keys {
		l.visitors[key] = append(l.visitors[key], now)
	}
	return func() {
		l.mu.Lock()
		defer l.mu.Unlock()
		for _, key := range keys {
			if times := l.visitors[key]; len(times) > 1 {
				l.visitors[key] = times[:len(times)-1]
			} else {
				delete(l.visitors, key)
			}
		}
	}, true
}

// reached reports whether a limit is used up. Zero means no limit.
func reached(count, limit int) bool {
	return limit > 0 && count >= limit
}

// visitorAddress is whom a request is counted against, and whether Cloudflare
// named them. A request without a usable header is counted against the proxy it
// came from, which all such requests share. No header that a caller can write is
// read. One IPv6 network counts as one visitor.
func visitorAddress(r *http.Request, behindCloudflare bool) (address netip.Addr, named bool) {
	if behindCloudflare {
		var err error
		address, err = netip.ParseAddr(r.Header.Get("CF-Connecting-IP"))
		named = err == nil
	}
	if !named {
		host, _, _ := net.SplitHostPort(r.RemoteAddr)
		address, _ = netip.ParseAddr(host)
	}
	address = address.Unmap()
	if address.Is6() {
		prefix, _ := address.Prefix(visitorBits)
		return prefix.Addr(), named
	}
	return address, named
}

// insertSession saves a new session and reports false once the day's total is reached.
func (s *Server) insertSession(ctx context.Context, token string, session *contract.Session) (created bool, err error) {
	err = pgx.BeginFunc(ctx, s.DB, func(tx pgx.Tx) error {
		limit := s.Sessions.TotalDaily
		if limit > 0 {
			// Requests take turns, on any copy of the service, so they cannot pass the limit together.
			if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock($1)`, sessionLockKey); err != nil {
				return err
			}
		}
		rows, err := tx.Query(ctx, `INSERT INTO app.sessions (token_hash, expires_at)
			SELECT $1, now() + $2::interval
			WHERE $3 = 0 OR (SELECT count(*) FROM app.sessions WHERE created_at > now() - interval '24 hours') < $3
			RETURNING expires_at`, hashToken(token), sessionLifetime, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		if created = rows.Next(); created {
			if err := rows.Scan(&session.ExpiresAt); err != nil {
				return err
			}
		}
		rows.Close()
		return rows.Err()
	})
	return created, err
}

func writeSessionLimit(w http.ResponseWriter) {
	writeError(w, http.StatusTooManyRequests, "too_many_requests", "Too many new sessions. Please try again later.")
}
