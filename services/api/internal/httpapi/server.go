// Package httpapi serves the routes defined in contracts/openapi.yaml, plus the
// internal ones that are not part of the public contract.
package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"log/slog"
	"net/http"
	"time"

	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

const maxBodyBytes = 64 << 10

// How long a request's database work may take, including the wait for a
// connection. Shorter than the server's write timeout and shutdown limit. A
// variable so that tests need not wait this long.
var requestTimeout = 8 * time.Second

// Config holds what the handlers depend on.
type Config struct {
	DB          *pgxpool.Pool
	Samples     []Sample
	Documents   fs.FS // the directory document storage paths are relative to
	WebOrigin   string
	SweepSecret string
	Waker       *Waker
	Log         *slog.Logger
	Sessions    SessionLimits
	Commit      string // what is deployed, when the host says
}

// Server implements the generated contract.ServerInterface.
type Server struct {
	Config
	visitors *visitorLimiter // nil when visitors are not limited
}

// New returns the API's HTTP handler.
func New(config Config) http.Handler {
	s := &Server{Config: config}
	if config.Sessions.PerVisitorHourly > 0 {
		s.visitors = newVisitorLimiter(config.Sessions.PerVisitorHourly)
	}
	mux := http.NewServeMux()
	mux.HandleFunc("POST /internal/sweep", s.sweep)
	contract.HandlerWithOptions(s, contract.StdHTTPServerOptions{
		BaseRouter:  mux,
		Middlewares: []contract.MiddlewareFunc{s.requireSession},
		ErrorHandlerFunc: func(w http.ResponseWriter, _ *http.Request, _ error) {
			writeInvalid(w)
		},
	})
	return s.guard(jsonRouteErrors(mux))
}

// jsonRouteErrors answers an unknown route or a wrong method with the contract's
// error object instead of the mux's plain text.
func jsonRouteErrors(mux *http.ServeMux) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler, pattern := mux.Handler(r)
		if pattern == "" {
			// Let the mux decide which it is, without sending what it writes.
			probe := &discard{header: http.Header{}}
			handler.ServeHTTP(probe, r)
			switch probe.status {
			case http.StatusNotFound:
				writeError(w, http.StatusNotFound, "not_found", "There is nothing at this address.")
				return
			case http.StatusMethodNotAllowed:
				w.Header().Set("Allow", probe.header.Get("Allow"))
				writeError(w, http.StatusMethodNotAllowed, "method_not_allowed", "This method is not supported here.")
				return
			}
		}
		mux.ServeHTTP(w, r)
	})
}

// discard records the status of a response and drops the rest.
type discard struct {
	header http.Header
	status int
}

func (d *discard) Header() http.Header         { return d.header }
func (d *discard) Write(p []byte) (int, error) { return len(p), nil }
func (d *discard) WriteHeader(status int)      { d.status = status }

// The methods worth naming in a log. Callers choose the method, so any other
// text is not written.
var loggedMethods = map[string]bool{
	http.MethodGet: true, http.MethodHead: true, http.MethodPost: true, http.MethodPut: true,
	http.MethodPatch: true, http.MethodDelete: true, http.MethodOptions: true,
}

// guard applies what every request gets: logging, security headers, the browser
// origin rule and the body size limit.
func (s *Server) guard(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		recorder := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
		method := r.Method
		if !loggedMethods[method] {
			method = "other"
		}
		// Only the route pattern is logged: a raw path or query can hold anything.
		// A panic is handled here because Go would log its value and the client's
		// address.
		defer func() {
			if value := recover(); value != nil {
				s.Log.Error("panic", "route", r.Pattern, "panic_type", fmt.Sprintf("%T", value))
				if !recorder.written {
					writeInternal(recorder)
				}
			}
			s.Log.Info("request", "method", method, "route", r.Pattern,
				"status", recorder.status, "duration_ms", time.Since(start).Milliseconds())
		}()

		header := recorder.Header()
		if s.Commit != "" {
			header.Set("X-Commit", s.Commit)
		}
		header.Set("Cache-Control", "no-store")
		header.Set("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
		header.Set("Referrer-Policy", "no-referrer")
		header.Set("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
		header.Set("X-Content-Type-Options", "nosniff")
		header.Set("X-Frame-Options", "DENY")
		header.Set("Vary", "Origin")

		// Server-to-server callers send no Origin. A browser on any other site is
		// refused before it can reach a handler.
		if origin := r.Header.Get("Origin"); origin != "" {
			if origin != s.WebOrigin {
				writeError(recorder, http.StatusForbidden, "origin_not_allowed", "This origin is not allowed.")
				return
			}
			header.Set("Access-Control-Allow-Origin", origin)
			if r.Method == http.MethodOptions {
				header.Set("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE")
				header.Set("Access-Control-Allow-Headers", "Authorization, Content-Type")
				header.Set("Access-Control-Max-Age", "600")
				recorder.WriteHeader(http.StatusNoContent)
				return
			}
		}

		if r.ContentLength > maxBodyBytes {
			writeTooLarge(recorder)
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes)
		ctx, cancel := context.WithTimeout(r.Context(), requestTimeout)
		defer cancel()
		r = r.WithContext(ctx) // the log line above reads the route from this copy
		next.ServeHTTP(recorder, r)
	})
}

type statusRecorder struct {
	http.ResponseWriter
	status  int
	written bool
}

func (r *statusRecorder) WriteHeader(status int) {
	r.status, r.written = status, true
	r.ResponseWriter.WriteHeader(status)
}

func (r *statusRecorder) Write(data []byte) (int, error) {
	r.written = true
	return r.ResponseWriter.Write(data)
}

func (s *Server) GetHealth(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, contract.Health{Status: "ok"})
}

func (s *Server) ListSamples(w http.ResponseWriter, _ *http.Request) {
	samples := make([]contract.Sample, len(s.Samples))
	for i, sample := range s.Samples {
		samples[i] = sample.Sample
	}
	writeJSON(w, http.StatusOK, map[string][]contract.Sample{"samples": samples})
}

// decodeBody reads exactly one JSON object with no unknown fields. On failure it
// writes the response and returns false.
func decodeBody(w http.ResponseWriter, r *http.Request, into any) bool {
	decoder := json.NewDecoder(r.Body)
	decoder.DisallowUnknownFields()
	err := decoder.Decode(into)
	if err == nil {
		if _, err = decoder.Token(); errors.Is(err, io.EOF) {
			return true
		}
	}
	var tooLarge *http.MaxBytesError
	if errors.As(err, &tooLarge) {
		writeTooLarge(w)
	} else {
		writeInvalid(w)
	}
	return false
}

// fail answers 500 and logs what kind of error happened. Error messages are not
// logged because they can quote stored or submitted values.
func (s *Server) fail(w http.ResponseWriter, operation string, err error) {
	s.Log.Error("request failed", "operation", operation, "error_type", errorType(err))
	writeInternal(w)
}

func errorType(err error) string {
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) {
		return "postgres " + pgErr.Code
	}
	for errors.Unwrap(err) != nil {
		err = errors.Unwrap(err)
	}
	return fmt.Sprintf("%T", err)
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if err := json.NewEncoder(w).Encode(body); err != nil {
		slog.Error("write response", "error_type", errorType(err))
	}
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, contract.Error{Code: code, Message: message})
}

func writeInternal(w http.ResponseWriter) {
	writeError(w, http.StatusInternalServerError, "internal", "Something went wrong. Please try again.")
}

func writeInvalid(w http.ResponseWriter) {
	writeError(w, http.StatusBadRequest, "invalid_request", "The request is not valid.")
}

func writeTooLarge(w http.ResponseWriter) {
	writeError(w, http.StatusRequestEntityTooLarge, "request_too_large", "The request is too large.")
}
