.PHONY: install dev test check docker
install:            ## install Python deps
	pip install -r server/requirements-dev.txt
dev:                ## run locally on http://localhost:8000 with SQLite
	cd server && FLASK_DEBUG=1 python -c "from wsgi import app; app.run(port=8000)"
test:               ## backend tests
	cd server && python -m pytest
check:              ## frontend syntax + template checks
	node tools/check-web.mjs web/js/*.js web/js/pages/*.js && node tools/check-imports.mjs web/js/*.js web/js/pages/*.js
docker:             ## production-like stack with Postgres
	docker compose up --build
