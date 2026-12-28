.PHONY: check test validate
check:
	python3 tools/check.py

# Needs uv, which fetches the pinned packages the first time.
test:
	uv run --frozen --isolated --no-config --extra pbix python -m unittest discover -s tests

validate: check
	claude plugin validate . --strict --profile directory
	claude plugin validate skills --strict
