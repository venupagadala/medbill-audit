package testdb_test

import (
	"os"
	"os/exec"
	"strings"
	"testing"

	"github.com/venupagadala/medbill-audit/services/api/internal/testdb"
)

// A skipped database test looks like a passing one, so a missing database must fail.
func TestFailsWithoutADatabase(t *testing.T) {
	if os.Getenv("TESTDB_CHILD") != "" {
		testdb.New(t)
		return
	}
	child := exec.Command(os.Args[0], "-test.run=^TestFailsWithoutADatabase$", "-test.v")
	child.Env = append(os.Environ(), "TESTDB_CHILD=1", "DATABASE_URL=")
	out, err := child.CombinedOutput()
	if err == nil || !strings.Contains(string(out), "DATABASE_URL is not set") {
		t.Fatalf("want a failure that names DATABASE_URL, got %v: %s", err, out)
	}
}
