package httpapi

import (
	"context"
	"log/slog"
	"net/http"
	"strings"
	"sync"
	"time"
)

// Long enough to reach the service; a sleeping one takes about a minute to start,
// which nothing waits for. The sweeper covers a call that is lost.
const wakeTimeout = 10 * time.Second

// Waker tells the AI service that a job is waiting. The call carries no case data.
type Waker struct {
	url, secret string
	client      *http.Client
	log         *slog.Logger
	ctx         context.Context
	cancel      context.CancelFunc
	calls       sync.WaitGroup
}

// NewWaker returns a Waker for the AI service at baseURL.
func NewWaker(baseURL, secret string, log *slog.Logger) *Waker {
	ctx, cancel := context.WithCancel(context.Background())
	return &Waker{
		url:    strings.TrimSuffix(baseURL, "/") + "/internal/wake",
		secret: secret,
		client: &http.Client{
			Timeout: wakeTimeout,
			// The secret is only ever sent to the configured address.
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
		log: log, ctx: ctx, cancel: cancel,
	}
}

// Wake sends the call in the background and returns at once.
func (w *Waker) Wake() {
	w.calls.Go(func() {
		request, err := http.NewRequestWithContext(w.ctx, http.MethodPost, w.url, http.NoBody)
		if err != nil {
			w.log.Warn("wake failed", "error_type", errorType(err))
			return
		}
		request.Header.Set("Authorization", "Bearer "+w.secret)
		response, err := w.client.Do(request)
		if err != nil {
			w.log.Warn("wake failed", "error_type", errorType(err))
			return
		}
		_ = response.Body.Close()
		if response.StatusCode >= http.StatusMultipleChoices {
			w.log.Warn("wake failed", "status", response.StatusCode)
		}
	})
}

// Close abandons calls in progress and waits for them to end.
func (w *Waker) Close() {
	w.cancel()
	w.calls.Wait()
}
