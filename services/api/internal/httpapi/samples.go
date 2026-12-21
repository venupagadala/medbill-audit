package httpapi

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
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
		samples = append(samples, sample)
	}
	return samples, nil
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
