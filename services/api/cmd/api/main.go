// Command api serves the medbill-audit HTTP API.
package main

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/venupagadala/medbill-audit/services/api/internal/httpapi"
)

const (
	// The database is reached through a session pooler with few connections.
	maxDBConns      = 5
	minSecretLength = 32
)

func main() {
	log := slog.New(slog.NewJSONHandler(os.Stdout, nil))
	slog.SetDefault(log)
	if err := run(log); err != nil {
		log.Error("api stopped", "error", err)
		os.Exit(1)
	}
}

func run(log *slog.Logger) error {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	env, err := requiredEnv("DATABASE_URL", "WEB_ORIGIN", "AI_URL", "AI_WAKE_SECRET", "SWEEP_SECRET")
	if err != nil {
		return err
	}
	// Errors name the variable and never its value.
	for _, name := range []string{"AI_WAKE_SECRET", "SWEEP_SECRET"} {
		if len(env[name]) < minSecretLength {
			return fmt.Errorf("%s must be at least %d characters", name, minSecretLength)
		}
	}
	for _, name := range []string{"WEB_ORIGIN", "AI_URL"} {
		u, err := url.Parse(env[name])
		if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" ||
			env[name] != u.Scheme+"://"+u.Host {
			return fmt.Errorf("%s must look like https://host[:port], with no path", name)
		}
	}

	// os.Root keeps every document read inside the directory, symlinks included.
	root, err := os.OpenRoot(cmp.Or(os.Getenv("SAMPLES_DIR"), "data/samples"))
	if err != nil {
		return err
	}
	defer func() { _ = root.Close() }()
	samples, err := httpapi.LoadSamples(root.FS())
	if err != nil {
		return err
	}

	config, err := pgxpool.ParseConfig(env["DATABASE_URL"])
	if err != nil {
		// The parser's message can quote the address, password included.
		return errors.New("DATABASE_URL is not a valid connection string")
	}
	config.MaxConns = maxDBConns
	db, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		return err
	}
	defer db.Close()
	waker := httpapi.NewWaker(env["AI_URL"], env["AI_WAKE_SECRET"], log)
	defer waker.Close()

	server := &http.Server{
		Addr: ":" + cmp.Or(os.Getenv("PORT"), "8080"),
		Handler: httpapi.New(httpapi.Config{
			DB:          db,
			Samples:     samples,
			Documents:   root.FS(),
			WebOrigin:   env["WEB_ORIGIN"],
			SweepSecret: env["SWEEP_SECRET"],
			Waker:       waker,
			Log:         log,
		}),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       2 * time.Minute,
	}

	failed := make(chan error, 1)
	go func() { failed <- server.ListenAndServe() }()
	log.Info("api listening", "address", server.Addr)

	select {
	case err := <-failed:
		if errors.Is(err, http.ErrServerClosed) {
			return nil
		}
		return err
	case <-ctx.Done():
		shutdown, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		return server.Shutdown(shutdown)
	}
}

func requiredEnv(names ...string) (map[string]string, error) {
	values := map[string]string{}
	var missing []error
	for _, name := range names {
		if values[name] = os.Getenv(name); values[name] == "" {
			missing = append(missing, fmt.Errorf("%s is not set", name))
		}
	}
	return values, errors.Join(missing...)
}
