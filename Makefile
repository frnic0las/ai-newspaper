run:
	python run.py

schedule:
	python run.py --schedule

dry-run:
	python run.py --dry-run

test:
	pytest tests/ --cov=agents --cov-report=term-missing
