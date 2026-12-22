package httpapi

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

const (
	tokenBytes      = 32
	sessionLifetime = 7 * 24 * time.Hour
)

// Routes marked `security: []` in the contract. Every other route needs a session.
var publicRoutes = map[string]bool{
	"GET /healthz":      true,
	"GET /v1/samples":   true,
	"POST /v1/sessions": true,
}

type sessionKey struct{}

// sessionID returns the session requireSession put on the request.
func sessionID(r *http.Request) contract.CaseId {
	id, _ := r.Context().Value(sessionKey{}).(contract.CaseId)
	return id
}

func (s *Server) requireSession(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if publicRoutes[r.Pattern] {
			next.ServeHTTP(w, r)
			return
		}
		token, ok := bearerToken(r)
		if !ok {
			writeUnauthorized(w)
			return
		}
		var id contract.CaseId
		err := s.DB.QueryRow(r.Context(),
			`SELECT id FROM app.sessions WHERE token_hash = $1 AND expires_at > now()`,
			hashToken(token)).Scan(&id)
		switch {
		case errors.Is(err, pgx.ErrNoRows):
			writeUnauthorized(w)
		case err != nil:
			s.fail(w, "authenticate", err)
		default:
			next.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), sessionKey{}, id)))
		}
	})
}

func (s *Server) CreateSession(w http.ResponseWriter, r *http.Request) {
	random := make([]byte, tokenBytes)
	_, _ = rand.Read(random) // never fails
	token := base64.RawURLEncoding.EncodeToString(random)

	release := func() {}
	if s.visitors != nil {
		address, named := visitorAddress(r, s.Sessions.BehindCloudflare)
		if s.Sessions.BehindCloudflare && !named {
			s.Log.Warn("no client address header")
		}
		var ok bool
		if release, ok = s.visitors.reserve(address); !ok {
			writeSessionLimit(w)
			return
		}
	}
	session := contract.Session{Token: token}
	switch created, err := s.insertSession(r.Context(), token, &session); {
	case err != nil:
		release()
		s.fail(w, "create session", err)
	case !created:
		release()
		writeSessionLimit(w)
	default:
		writeJSON(w, http.StatusCreated, session)
	}
}

func bearerToken(r *http.Request) (string, bool) {
	token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
	return token, ok && token != ""
}

// hashToken is what is stored. The token is 256 random bits, so a fast hash is enough.
func hashToken(token string) []byte {
	sum := sha256.Sum256([]byte(token))
	return sum[:]
}

func writeUnauthorized(w http.ResponseWriter) {
	w.Header().Set("WWW-Authenticate", "Bearer")
	writeError(w, http.StatusUnauthorized, "unauthorized", "Your session is missing or has expired.")
}
