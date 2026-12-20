.PHONY: up-infra up down reset-db migrate verify-rls proto proto-python proto-go corpus

POSTGRES_CONTAINER ?= docmind-postgres
POSTGRES_USER ?= postgres
POSTGRES_DB ?= docmind
DOCMIND_APP_USER ?= docmind_app

up-infra:
	docker compose up -d postgres redis

up:
	docker compose up --build -d

down:
	docker compose down

reset-db:
	docker compose down -v
	docker compose up -d postgres redis

migrate:
	@for f in db/migrations/001_schema.sql db/migrations/002_rls_policies.sql db/migrations/003_hybrid_search_fn.sql; do \
		echo "Applying $$f ..."; \
		docker exec -i $(POSTGRES_CONTAINER) psql -v ON_ERROR_STOP=1 -U $(POSTGRES_USER) -d $(POSTGRES_DB) < $$f; \
	done

verify-rls:
	docker exec -i $(POSTGRES_CONTAINER) psql -v ON_ERROR_STOP=1 -U $(DOCMIND_APP_USER) -d $(POSTGRES_DB) < db/verify_rls.sql

corpus:
	python corpus/generate_corpus.py

proto: proto-python proto-go

proto-python:
	mkdir -p rag-worker/src/docmind_worker/pb
	python -m pip install -q 'grpcio-tools==1.78.0'
	python -m grpc_tools.protoc \
		-I proto \
		--python_out=rag-worker/src/docmind_worker/pb \
		--pyi_out=rag-worker/src/docmind_worker/pb \
		--grpc_python_out=rag-worker/src/docmind_worker/pb \
		proto/docmind.proto
	python -c "from pathlib import Path; p = Path('rag-worker/src/docmind_worker/pb/docmind_pb2_grpc.py'); p.write_text(p.read_text(encoding='utf-8').replace('import docmind_pb2 as docmind__pb2', 'from . import docmind_pb2 as docmind__pb2'), encoding='utf-8')"

proto-go:
	mkdir -p gateway/internal/pb
	protoc \
		-I proto \
		--go_out=gateway/internal/pb --go_opt=paths=source_relative \
		--go-grpc_out=gateway/internal/pb --go-grpc_opt=paths=source_relative \
		proto/docmind.proto
