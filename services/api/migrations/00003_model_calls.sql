-- +goose Up
-- How many model calls were made each day (UTC). The AI service sleeps and restarts, so it cannot
-- keep the count for its daily limit in memory, and no other table records calls that failed.
CREATE TABLE app.model_calls (
    day    date PRIMARY KEY,
    calls  integer NOT NULL
);
GRANT SELECT, INSERT, UPDATE ON app.model_calls TO medbill_ai;

-- Most documents are read without a model. NULL says that none was used.
ALTER TABLE app.extractions ALTER COLUMN model_version DROP NOT NULL, ALTER COLUMN prompt_version DROP NOT NULL;

-- +goose Down
UPDATE app.extractions SET model_version = '', prompt_version = '' WHERE model_version IS NULL;
ALTER TABLE app.extractions ALTER COLUMN model_version SET NOT NULL, ALTER COLUMN prompt_version SET NOT NULL;
DROP TABLE app.model_calls;
