package httpapi

import (
	"net/http"
	"net/http/httptest"
	"sync"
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
	if held := time.Since(start); held > 5*time.Second {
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

func TestOnlyOneWakeCallIsOutAndOneMoreFollows(t *testing.T) {
	release := make(chan struct{})
	a := newAPI(t, func(http.ResponseWriter, *http.Request) { <-release })
	releaseAll := sync.OnceFunc(func() { close(release) })
	t.Cleanup(releaseAll) // a failure must not leave the fake waiting
	a.waker.Wake()
	a.wake()
	for range 20 {
		a.waker.Wake()
	}
	// The fake holds the first call, so anything else sent now would be a second one.
	select {
	case <-a.wakes:
		t.Fatal("a second call was sent while the first was out")
	case <-time.After(300 * time.Millisecond):
	}
	releaseAll()
	a.wake()
	a.waker.calls.Wait()
	if extra := len(a.wakes); extra != 0 {
		t.Fatalf("%d more calls than expected", extra)
	}
}

func TestTheWakeCallWaitsForASleepingServiceToStart(t *testing.T) {
	if timeout := NewWaker("http://ai.example", "secret", nil).client.Timeout; timeout < 90*time.Second {
		t.Fatalf("got %s", timeout)
	}
}

func TestTheWakeCallDoesNotFollowRedirects(t *testing.T) {
	followed := make(chan struct{}, 1)
	other := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { followed <- struct{}{} }))
	t.Cleanup(other.Close)
	a := newAPI(t, func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, other.URL, http.StatusTemporaryRedirect)
	})
	a.waker.Wake()
	a.waker.calls.Wait()
	a.wake()
	if len(followed) != 0 {
		t.Fatal("the call followed a redirect")
	}
}
