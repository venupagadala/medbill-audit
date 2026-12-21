package httpapi

import (
	"encoding/json"
	"fmt"
	"io/fs"

	"github.com/venupagadala/medbill-audit/services/api/internal/contract"
)

// LoadSamples reads every */sample.json file, ordered by directory name.
func LoadSamples(dir fs.FS) ([]contract.Sample, error) {
	paths, err := fs.Glob(dir, "*/sample.json")
	if err != nil {
		return nil, err
	}
	if len(paths) == 0 {
		return nil, fmt.Errorf("no samples found; check SAMPLES_DIR")
	}
	samples := make([]contract.Sample, 0, len(paths))
	for _, path := range paths {
		data, err := fs.ReadFile(dir, path)
		if err != nil {
			return nil, err
		}
		var sample contract.Sample
		if err := json.Unmarshal(data, &sample); err != nil {
			return nil, fmt.Errorf("%s: %w", path, err)
		}
		samples = append(samples, sample)
	}
	return samples, nil
}
