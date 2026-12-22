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
	TotalDaily       int
	// Set only where every request comes through Cloudflare, as on Render. It sets
	// CF-Connecting-IP itself; anywhere else a caller could write it.
	BehindCloudflare bool
}

// Any number that no other advisory lock uses.
const sessionLockKey = 4_716_001

// visitorLimiter counts each visitor's recent sessions. It is kept in memory
// only, under a hash keyed with a secret that dies with the process, so no
// address can be read from it or from the database. A restart forgets it; the
// total limit, counted from the database, still holds.
type visitorLimiter struct {
	limit int
	key   [32]byte
	now   func() time.Time

	mu       sync.Mutex
	visitors map[[32]byte][]time.Time
}

func newVisitorLimiter(limit int) *visitorLimiter {
	l := &visitorLimiter{limit: limit, now: time.Now, visitors: map[[32]byte][]time.Time{}}
	_, _ = rand.Read(l.key[:]) // never fails
	return l
}

func (l *visitorLimiter) hash(address netip.Addr) (sum [32]byte) {
	mac := hmac.New(sha256.New, l.key[:])
	mac.Write(address.AsSlice())
	copy(sum[:], mac.Sum(nil))
	return sum
}

// reserve counts one more session for the address, unless it has had its share
// this hour. release takes the count back, for a session that was not made.
func (l *visitorLimiter) reserve(address netip.Addr) (release func(), ok bool) {
	visitor := l.hash(address)
	l.mu.Lock()
	defer l.mu.Unlock()
	now := l.now()
	// The total limit keeps this small enough to look through every time.
	for key, times := range l.visitors {
		for len(times) > 0 && now.Sub(times[0]) >= time.Hour {
			times = times[1:]
		}
		if len(times) == 0 {
			delete(l.visitors, key)
		} else {
			l.visitors[key] = times
		}
	}
	if len(l.visitors[visitor]) >= l.limit {
		return nil, false
	}
	l.visitors[visitor] = append(l.visitors[visitor], now)
	return func() {
		l.mu.Lock()
		defer l.mu.Unlock()
		if times := l.visitors[visitor]; len(times) > 1 {
			l.visitors[visitor] = times[:len(times)-1]
		} else {
			delete(l.visitors, visitor)
		}
	}, true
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
		prefix, _ := address.Prefix(64)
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
