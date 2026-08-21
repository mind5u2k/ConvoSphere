.PHONY: help install dev backend frontend test lint format up down logs clean seed

help:
	@echo "ConvoSphere — available targets"
	@echo ""
	@echo "  make install    Install backend and frontend dependencies"
	@echo "  make backend    Run the API on http://localhost:8000"
	@echo "  make frontend   Run the UI on http://localhost:3000"
	@echo "  make test       Run the backend test suite"
	@echo "  make lint       Lint the backend with ruff"
	@echo "  make format     Auto-format the backend with ruff"
	@echo "  make up         Start the full stack with Docker Compose"
	@echo "  make down       Stop the stack and remove volumes"
	@echo "  make logs       Tail Docker Compose logs"
	@echo "  make seed       Create demo users and a conversation"
	@echo "  make clean      Remove build artifacts and local databases"

install:
	cd backend && pip install -r requirements-dev.txt
	cd frontend && npm install

backend:
	cd backend && uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

test:
	cd backend && pytest -v

lint:
	cd backend && ruff check app tests

format:
	cd backend && ruff format app tests && ruff check --fix app tests

up:
	docker compose up --build

down:
	docker compose down -v

logs:
	docker compose logs -f

seed:
	cd backend && python -m scripts.seed

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	rm -rf backend/.pytest_cache backend/.ruff_cache backend/*.db
	rm -rf frontend/dist frontend/node_modules/.vite
