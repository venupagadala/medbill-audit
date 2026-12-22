.PHONY: setup generate check-generated db-up db-down db-reset migrate verify verify-api verify-python verify-web dev-api dev-ai dev-web

DB_PORT ?= 54329
export DATABASE_URL ?= postgres://postgres:postgres@localhost:$(DB_PORT)/medbill?sslmode=disable
# The AI service's own login, which has the limited medbill_ai role.
export AI_DATABASE_URL ?= postgres://medbill_ai_local:local-ai-password-not-for-production@localhost:$(DB_PORT)/medbill?sslmode=disable
GOOSE = cd services/api && go tool goose -dir migrations postgres "$(DATABASE_URL)"

setup:
	uv sync --all-packages --all-groups --locked
	cd apps/web && pnpm install --frozen-lockfile
	cd apps/web && pnpm exec playwright install chromium
	cd services/api && go mod download

generate:
	uv run datamodel-codegen --input contracts/openapi.yaml --input-file-type openapi \
		--output contracts/python/src/medbill_contracts/models.py --output-model-type pydantic_v2.BaseModel \
		--target-python-version 3.13 --use-annotated --use-union-operator --use-standard-collections \
		--disable-timestamp
	cd services/api && go tool oapi-codegen -config oapi-codegen.yaml ../../contracts/openapi.yaml
	cd apps/web && pnpm exec openapi-typescript ../../contracts/openapi.yaml -o src/lib/api/schema.d.ts
	uv run python -m medbill_data.render data/samples
	uv run python -m medbill_ai.precompute data/samples

# Regenerates everything and fails if that changes a file.
check-generated:
	@./scripts/check-generated.sh

db-up:
	DB_PORT=$(DB_PORT) docker compose up -d --wait db

db-down:
	docker compose down

# Deletes this checkout's local database. Needed after editing an unmerged migration.
db-reset:
	docker compose down --volumes
	$(MAKE) migrate

migrate: db-up
	$(GOOSE) up
	docker compose exec -T db psql -q -U postgres -d medbill -v ON_ERROR_STOP=1 < scripts/local-ai-login.sql

# The three parts are independent, so they run at the same time.
verify: check-generated migrate
	$(MAKE) -j3 verify-api verify-python verify-web

verify-api:
	cd services/api && test -z "$$(gofmt -l cmd internal migrations)" && go vet ./... && go test -count=1 -race ./...

verify-python:
	uv run ruff check . && uv run ruff format --check .
	uv run mypy contracts/python/src data/src data/tests services/ai/src services/ai/tests scripts
	uv run pytest -q

verify-web:
	cd apps/web && pnpm typecheck && pnpm lint && pnpm build && pnpm e2e

# Local values only; hosted environments set their own secrets. Needs `make migrate`.
dev-api:
	cd services/api && SAMPLES_DIR=../../data/samples \
		WEB_ORIGIN=http://localhost:3000 AI_URL=http://localhost:8081 \
		AI_WAKE_SECRET=local-wake-secret-not-for-production \
		SWEEP_SECRET=local-sweep-secret-not-for-production \
		go run ./cmd/api

# GEMINI_API_KEY is optional. Without it, columns that code cannot name stay unclear.
dev-ai:
	SAMPLES_DIR=data/samples AI_WAKE_SECRET=local-wake-secret-not-for-production \
		uv run python -m medbill_ai.main

dev-web:
	cd apps/web && API_URL=http://localhost:8080 pnpm dev
