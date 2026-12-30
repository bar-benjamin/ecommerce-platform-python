SERVICES := identity catalog ordering payments notifications

.PHONY: setup up down test check logs

setup: ## Create local secrets and install the development tools
	./scripts/setup.sh
	uv sync

up: ## Build and start everything
	docker compose up --build --detach --wait

down: ## Stop everything and keep the data
	docker compose down

test: ## Run the tests against the running stack
	uv run pytest

check: ## Lint and type-check
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy libs/shop_common/shop_common $(foreach s,$(SERVICES),services/$(s)/$(s)) scripts

logs: ## Follow the service logs
	docker compose logs --follow identity catalog ordering payments notifications
