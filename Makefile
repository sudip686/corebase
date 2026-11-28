.PHONY: install dev test test-pg check docker smoke regression regression-pg e2e predeploy verify
install:            ## install Python deps
	pip install -r server/requirements-dev.txt
dev:                ## run locally on http://localhost:8000 with SQLite
	cd server && FLASK_DEBUG=1 python -c "from wsgi import app; app.run(port=8000)"
test:               ## backend tests
	cd server && python -m pytest
test-pg:            ## backend tests against PostgreSQL: TEST_DATABASE_URL=postgresql://user:pass@host/db make test-pg
	cd server && TEST_DATABASE_URL=$${TEST_DATABASE_URL:?set TEST_DATABASE_URL} python -m pytest
check:              ## frontend syntax + template checks
	node tools/check-web.mjs web/js/*.js web/js/pages/*.js && node tools/check-imports.mjs web/js/*.js web/js/pages/*.js
docker:             ## production-like stack with Postgres
	docker compose up --build
smoke:              ## headless render test of every screen against a temporary server
	rm -rf /tmp/cb-smoke-db && mkdir -p /tmp/cb-smoke-db
	cd server && (DATABASE_URL=sqlite:////tmp/cb-smoke-db/s.db ADMIN_EMAIL=smoke@corebase.local ADMIN_PASSWORD=Smoke123! SECRET_KEY=smoke-secret-key-0123456789abcdef python -c "from wsgi import app; app.run(port=8099, threaded=True)" & echo $$! > /tmp/cb-smoke-db/pid) && sleep 3
	node tools/smoke/run.mjs http://127.0.0.1:8099 smoke@corebase.local Smoke123!; rc=$$?; kill `cat /tmp/cb-smoke-db/pid`; exit $$rc
regression:         ## 50-hole regression run through the HTTP API (fresh SQLite database)
	python tools/regression/run.py
regression-pg:      ## same against an EMPTY PostgreSQL database: REGRESSION_DATABASE_URL=postgresql://... make regression-pg
	python tools/regression/run.py --pg $${REGRESSION_DATABASE_URL:?set REGRESSION_DATABASE_URL}
e2e:                ## real-browser end-to-end test (needs Playwright + Chrome, see tools/browser)
	python tools/browser/e2e.py
predeploy:          ## run before every deploy: unit tests, web checks, smoke, 50-hole regression
	$(MAKE) test
	$(MAKE) check
	$(MAKE) smoke
	$(MAKE) regression
	@echo "predeploy: all checks passed — safe to deploy"
verify:             ## same gate as predeploy, quiet: one line per step, full log in /tmp/cb-verify.log (add E2E=1 for the browser test)
	@tools/verify.sh $(if $(E2E),--e2e,)
