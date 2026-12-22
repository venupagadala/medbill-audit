package httpapi

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"path"
	"regexp"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

// Sample is a committed sample bill and the files a case made from it points to.
type Sample struct {
	contract.Sample
	documents []document
	results   *results // nil when the sample has none, so its cases are processed when created
}

// results are what the Python pipeline made of a sample in advance, written to
// its results.json by `make generate`.
type results struct {
	Status          contract.CaseStatus `json:"status"`
	PipelineVersion string              `json:"pipelineVersion"`
	ModelVersion    string              `json:"modelVersion"`
	PromptVersion   string              `json:"promptVersion"`
	RulesVersion    string              `json:"rulesVersion"`
	Extractions     []struct {
		Kind          contract.DocumentKind `json:"kind"`
		Data          json.RawMessage       `json:"data"`
		UnclearFields json.RawMessage       `json:"unclearFields"`
	} `json:"extractions"`
	Audit json.RawMessage `json:"audit"` // absent unless the status is ready
}

type document struct {
	kind   contract.DocumentKind
	path   string // relative to the samples directory
	sha256 string
	pages  int
}

// A page object, as opposed to the /Pages tree node. It matches the uncompressed
// PDFs our renderer writes; anything else is refused at startup.
var pdfPage = regexp.MustCompile(`/Type\s*/Page\b`)

// LoadSamples reads every */sample.json file and its PDFs, ordered by directory name.
func LoadSamples(dir fs.FS) ([]Sample, error) {
	paths, err := fs.Glob(dir, "*/sample.json")
	if err != nil {
		return nil, err
	}
	if len(paths) == 0 {
		return nil, fmt.Errorf("no samples found; check SAMPLES_DIR")
	}
	samples := make([]Sample, 0, len(paths))
	for _, file := range paths {
		data, err := fs.ReadFile(dir, file)
		if err != nil {
			return nil, err
		}
		var sample Sample
		if err := json.Unmarshal(data, &sample.Sample); err != nil {
			return nil, fmt.Errorf("%s: %w", file, err)
		}
		kinds := []contract.DocumentKind{contract.DocumentKindBill}
		if sample.HasEob {
			kinds = append(kinds, contract.DocumentKindEob)
		}
		for _, kind := range kinds {
			doc, err := loadDocument(dir, path.Join(path.Dir(file), string(kind)+".pdf"), kind)
			if err != nil {
				return nil, err
			}
			sample.documents = append(sample.documents, doc)
		}
		if sample.results, err = loadResults(dir, path.Join(path.Dir(file), "results.json")); err != nil {
			return nil, err
		}
		samples = append(samples, sample)
	}
	return samples, nil
}

func loadResults(dir fs.FS, file string) (*results, error) {
	data, err := fs.ReadFile(dir, file)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var saved results
	if err := json.Unmarshal(data, &saved); err != nil {
		return nil, fmt.Errorf("%s: %w", file, err)
	}
	if !saved.Status.Valid() || len(saved.Extractions) == 0 || (saved.Status == "ready") != (saved.Audit != nil) {
		return nil, fmt.Errorf("%s: incomplete results; run make generate", file)
	}
	return &saved, nil
}

func loadDocument(dir fs.FS, file string, kind contract.DocumentKind) (document, error) {
	data, err := fs.ReadFile(dir, file)
	if err != nil {
		return document{}, err
	}
	pages := len(pdfPage.FindAll(data, -1))
	if pages == 0 {
		return document{}, fmt.Errorf("%s: no PDF pages found", file)
	}
	sum := sha256.Sum256(data)
	return document{kind: kind, path: file, sha256: hex.EncodeToString(sum[:]), pages: pages}, nil
}
