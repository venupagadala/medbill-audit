package httpapi

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// contractCodes reads the list under Error.code, such as "404 case_not_found, ...;".
func contractCodes(t *testing.T) map[string]string {
	t.Helper()
	contract, err := os.ReadFile("../../../../contracts/openapi.yaml")
	if err != nil {
		t.Fatal(err)
	}
	list := regexp.MustCompile(`(?s)Stable identifier\.(.*?)message:`).FindStringSubmatch(string(contract))
	if list == nil {
		t.Fatal("the contract has no list of error codes")
	}
	codes := map[string]string{}
	for _, group := range regexp.MustCompile(`(\d{3}) ([a-z_,\s]+)`).FindAllStringSubmatch(list[1], -1) {
		for _, code := range strings.FieldsFunc(group[2], func(r rune) bool { return r == ',' || r == ' ' || r == '\n' }) {
			codes[code] = group[1]
		}
	}
	return codes
}

func TestEveryErrorTheServiceSendsIsInTheContract(t *testing.T) {
	statuses := map[string]string{
		"BadRequest": "400", "Unauthorized": "401", "Forbidden": "403", "NotFound": "404",
		"MethodNotAllowed": "405", "Conflict": "409", "RequestEntityTooLarge": "413",
		"TooManyRequests": "429", "InternalServerError": "500",
	}
	call := regexp.MustCompile(`writeError\(\w+, http\.Status(\w+), "(\w+)"`)
	codes := contractCodes(t)

	files, err := filepath.Glob("*.go")
	if err != nil {
		t.Fatal(err)
	}
	sent := 0
	for _, file := range files {
		if strings.HasSuffix(file, "_test.go") {
			continue
		}
		source, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		matches := call.FindAllStringSubmatch(string(source), -1)
		// A call whose code is not written out would escape this test.
		if calls := strings.Count(string(source), "writeError(") - strings.Count(string(source), "func writeError("); calls != len(matches) {
			t.Errorf("%s: %d calls to writeError, %d with a literal status and code", file, calls, len(matches))
		}
		for _, match := range matches {
			sent++
			if status := statuses[match[1]]; status == "" || codes[match[2]] != status {
				t.Errorf("%s: %s %s is not in the contract", file, status, match[2])
			}
		}
	}
	if sent == 0 {
		t.Fatal("found no errors to check")
	}
}
