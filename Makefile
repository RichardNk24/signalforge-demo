up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f api worker scheduler

test:
	docker compose run --rm api pytest -q
