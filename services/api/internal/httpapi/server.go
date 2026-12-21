// Package httpapi serves the routes defined in contracts/openapi.yaml.
package httpapi

import (
	"encoding/json"
	"log/slog"
	"net/http"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

// Server implements the generated contract.ServerInterface.
type Server struct {
	samples []contract.Sample
}

// New returns the API's HTTP handler.
func New(samples []contract.Sample) http.Handler {
	return contract.HandlerWithOptions(&Server{samples: samples}, contract.StdHTTPServerOptions{
		ErrorHandlerFunc: func(w http.ResponseWriter, _ *http.Request, _ error) {
			writeError(w, http.StatusBadRequest, "invalid_request", "The request is not valid.")
		},
	})
}

func (s *Server) GetHealth(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, contract.Health{Status: "ok"})
}

func (s *Server) ListSamples(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string][]contract.Sample{"samples": s.samples})
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if err := json.NewEncoder(w).Encode(body); err != nil {
		slog.Error("write response", "error", err)
	}
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, contract.Error{Code: code, Message: message})
}
