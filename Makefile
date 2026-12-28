.PHONY: check validate eval
check:
	python3 tools/check.py
	python3 -m unittest discover -s tests

validate: check
	claude plugin validate . --strict --profile directory
	claude plugin validate skills --strict

# Runs real sessions with and without the plugin, so it uses your own plan or credits.
eval:
	claude plugin eval . --no-publish
