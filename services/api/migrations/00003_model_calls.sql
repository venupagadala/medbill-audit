-- +goose Up
-- How many model calls were made each day (UTC). The AI service sleeps and restarts, so it cannot
-- keep the count for its daily limit in memory, and no other table records calls that failed.
CREATE TABLE app.model_calls (
    day    date PRIMARY KEY,
    calls  integer NOT NULL
);
GRANT SELECT, INSERT, UPDATE ON app.model_calls TO medbill_ai;

-- +goose Down
DROP TABLE app.model_calls;
