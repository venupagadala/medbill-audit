// Command api serves the medbill-audit HTTP API.
package main

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"slices"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/venupagadala/medbill-audit/services/api/internal/httpapi"
)

const (
	// The database is reached through a session pooler with few connections.
	maxDBConns       = 5
	statementTimeout = "5s"
	shutdownTimeout  = 10 * time.Second
	startupTimeout   = 15 * time.Second
	minSecretLength  = 32
	// Limits on new sessions when hosted. The total also bounds how much visitors
	// can store: sessions last 7 days and the free database holds 500 MB.
	sessionsPerVisitorHourly = 10
	sessionsPerVisitorDaily  = 20
	sessionsPerSiteDaily     = 40
	sessionsDaily            = 200
)

// Secrets written in this public repository for local use.
var publishedSecrets = []string{"local-wake-secret-not-for-production", "local-sweep-secret-not-for-production"}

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
	config, err := poolConfig(env["DATABASE_URL"])
	if err != nil {
		return err
	}
	hosted, err := checkSettings(env, config.ConnConfig)
	if err != nil {
		return err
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

	if hosted {
		checkLoginOnConnect(config)
	}
	db, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		return err
	}
	if hosted {
		if err := checkDatabase(ctx, db, log); err != nil {
			db.Close()
			return err
		}
	}
	waker := httpapi.NewWaker(env["AI_URL"], env["AI_WAKE_SECRET"], log)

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
			Sessions:    sessionLimits(hosted),
			Commit:      os.Getenv("RENDER_GIT_COMMIT"),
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
		shutdown(server, func() { waker.Close(); db.Close() }, shutdownTimeout, log)
		return nil
	}
}

func sessionLimits(hosted bool) httpapi.SessionLimits {
	if !hosted {
		return httpapi.SessionLimits{}
	}
	return httpapi.SessionLimits{
		PerVisitorHourly: sessionsPerVisitorHourly,
		PerVisitorDaily:  sessionsPerVisitorDaily,
		PerSiteDaily:     sessionsPerSiteDaily,
		TotalDaily:       sessionsDaily,
		BehindCloudflare: os.Getenv("RENDER") == "true", // Render sets it.
	}
}

// checkSettings refuses values that are unsafe, and reports whether any address is
// on another machine. Its errors name the variable and
// never its value.
func checkSettings(env map[string]string, database *pgx.ConnConfig) (hosted bool, err error) {
	// The first attempt and every fallback: with sslmode "prefer" or "allow" one of
	// them is not encrypted.
	attempts := append([]*pgconn.FallbackConfig{{Host: database.Host, TLSConfig: database.TLSConfig}},
		database.Fallbacks...)
	for _, attempt := range attempts {
		if !isLocal(attempt.Host) {
			hosted = true
			// pgx skips its own check for every mode below verify-full.
			if attempt.TLSConfig == nil || attempt.TLSConfig.InsecureSkipVerify {
				return false, errors.New("DATABASE_URL must use sslmode=verify-full when it is not local")
			}
		}
	}
	for _, name := range []string{"WEB_ORIGIN", "AI_URL"} {
		u, err := url.Parse(env[name])
		if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" ||
			env[name] != u.Scheme+"://"+u.Host {
			return false, fmt.Errorf("%s must look like https://host[:port], with no path", name)
		}
		if !isLocal(u.Hostname()) {
			hosted = true
			if u.Scheme != "https" {
				return false, fmt.Errorf("%s must use https when it is not local", name)
			}
		}
	}
	for _, name := range []string{"AI_WAKE_SECRET", "SWEEP_SECRET"} {
		if len(env[name]) < minSecretLength {
			return false, fmt.Errorf("%s must be at least %d characters", name, minSecretLength)
		}
		if hosted && slices.Contains(publishedSecrets, env[name]) {
			return false, fmt.Errorf("%s is a published placeholder; set a random value", name)
		}
	}
	if env["AI_WAKE_SECRET"] == env["SWEEP_SECRET"] {
		return false, errors.New("AI_WAKE_SECRET and SWEEP_SECRET must be different")
	}
	return hosted, nil
}

// isLocal reports whether a host is this machine. A path is a Unix socket.
func isLocal(host string) bool {
	ip := net.ParseIP(host)
	return host == "localhost" || (ip != nil && ip.IsLoopback()) || strings.HasPrefix(host, "/")
}

// shutdown returns within limit. Requests still running then are cut off, which
// cancels their database work, and resources that will not close are left to the
// exiting process.
func shutdown(server *http.Server, release func(), limit time.Duration, log *slog.Logger) {
	ctx, cancel := context.WithTimeout(context.Background(), limit)
	defer cancel()
	if err := server.Shutdown(ctx); err != nil {
		log.Warn("cutting off requests at shutdown")
		_ = server.Close()
	}
	released := make(chan struct{})
	go func() {
		release()
		close(released)
	}()
	select {
	case <-released:
	case <-ctx.Done():
		log.Warn("shutdown limit reached")
	}
}

func poolConfig(databaseURL string) (*pgxpool.Config, error) {
	config, err := pgxpool.ParseConfig(databaseURL)
	if err != nil {
		// The parser's message can quote the address, password included.
		return nil, errors.New("DATABASE_URL is not a valid connection string, or its sslrootcert file cannot be read")
	}
	config.MaxConns = maxDBConns
	// Set with a statement: a session pooler keeps it for the connection, but may
	// not pass on a startup parameter.
	config.AfterConnect = func(ctx context.Context, conn *pgx.Conn) error {
		_, err := conn.Exec(ctx, "SET statement_timeout = '"+statementTimeout+"'")
		return err
	}
	return config, nil
}

// checkLoginOnConnect makes every new connection refuse a login that may do more
// than the service should, so that none is ever used.
func checkLoginOnConnect(config *pgxpool.Config) {
	setUp := config.AfterConnect
	config.AfterConnect = func(ctx context.Context, conn *pgx.Conn) error {
		if err := setUp(ctx, conn); err != nil {
			return err
		}
		return httpapi.CheckLogin(ctx, conn)
	}
}

// checkDatabase connects once at startup and stops the service on a wrong login.
// A database that cannot be reached may only be paused, so the service starts,
// and the check is made when a connection is.
func checkDatabase(ctx context.Context, db *pgxpool.Pool, log *slog.Logger) error {
	ctx, cancel := context.WithTimeout(ctx, startupTimeout)
	defer cancel()
	err := db.Ping(ctx)
	if errors.Is(err, httpapi.ErrLogin) {
		return err
	}
	if err != nil { // The message can quote the address.
		log.Error("database not usable", "error_type", fmt.Sprintf("%T", err))
	}
	return nil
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
