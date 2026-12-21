.PHONY: test frontend serve
frontend:
	cd callguard-sentinel && npm ci --legacy-peer-deps && npx --no-install tsc -p tsconfig.app.json && npm run build

test:
	python -m unittest discover -s tests -v

serve:
	python -m uvicorn sentinel.server:app --ws-max-size 100000
