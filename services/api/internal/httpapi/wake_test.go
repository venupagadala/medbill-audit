package httpapi

import (
	"net/http"
	"testing"
	"time"
)

func TestWakeCarriesTheSecretAndNoCaseData(t *testing.T) {
	a := newAPI(t)
	a.createCase(a.session())
	want := wakeCall{"POST", "/internal/wake", "Bearer " + wakeSecret, ""}
	if got := a.wake(); got != want {
		t.Fatalf("got %+v", got)
	}
}

func TestASlowOrBrokenAIServiceDoesNotFailOrHoldTheRequest(t *testing.T) {
	release := make(chan struct{})
	a := newAPI(t, func(w http.ResponseWriter, _ *http.Request) {
		<-release
		w.WriteHeader(http.StatusBadGateway)
	})
	t.Cleanup(func() { close(release) })

	start := time.Now()
	a.createCase(a.session())
	a.wake()
	if held := time.Since(start); held > wakeTimeout/2 {
		t.Fatalf("the request waited %s", held)
	}

	// Shutting down ends the call still waiting.
	closed := make(chan struct{})
	go func() { a.waker.Close(); close(closed) }()
	select {
	case <-closed:
	case <-time.After(wakeTimeout / 2):
		t.Fatal("Close did not end the call")
	}
}

func TestAnUnreachableAIServiceDoesNotFailTheRequest(t *testing.T) {
	a := newAPI(t)
	a.waker.url = "http://127.0.0.1:1/internal/wake"
	a.createCase(a.session())
	a.waker.calls.Wait()
}
