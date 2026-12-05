PYTHONPATH := src
export PYTHONPATH

.PHONY: run test tape

run: tape
	python3 -m mm --tape data/sample_tape.json

test: tape
	python3 -m unittest discover -s tests -p 'test_mm_*.py'

tape:
	python3 -c 'from pathlib import Path; from mm.tape import DEFAULT_SEED, generate, save; tick, steps = generate(seed=DEFAULT_SEED); save(Path("data/sample_tape.json"), tick, steps, seed=DEFAULT_SEED)'
