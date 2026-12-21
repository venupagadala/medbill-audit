package httpapi

import (
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"testing/fstest"
)

func get(t *testing.T, handler http.Handler, path string) *httptest.ResponseRecorder {
	t.Helper()
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, path, nil))
	return response
}

func TestHealth(t *testing.T) {
	response := get(t, New(nil), "/healthz")
	if response.Code != http.StatusOK || strings.TrimSpace(response.Body.String()) != `{"status":"ok"}` {
		t.Fatalf("got %d %s", response.Code, response.Body)
	}
}

func TestListSamplesReturnsTheCommittedSamples(t *testing.T) {
	samples, err := LoadSamples(os.DirFS("../../../../data/samples"))
	if err != nil {
		t.Fatal(err)
	}
	response := get(t, New(samples), "/v1/samples")
	if response.Code != http.StatusOK || !strings.Contains(response.Body.String(), `"id":"er-001"`) {
		t.Fatalf("got %d %s", response.Code, response.Body)
	}
}

func TestLoadSamplesFails(t *testing.T) {
	tests := map[string]fstest.MapFS{
		"when there are none":     {},
		"when a file is not JSON": {"x/sample.json": {Data: []byte("{")}},
	}
	for name, dir := range tests {
		t.Run(name, func(t *testing.T) {
			if _, err := LoadSamples(dir); err == nil {
				t.Fatal("want an error")
			}
		})
	}
}
