.PHONY: run schedule dry-run pdf test verbose

run:
	python run.py

schedule:
	python run.py --schedule

dry-run:
	python run.py --dry-run

pdf:
	python run.py --pdf-only

test:
	pytest tests/ --cov=agents --cov-report=term-missing -v

verbose:
	python run.py --verbose
