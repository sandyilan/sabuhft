# Pinned interpreter. The agent and tests use the Python standard library only.
FROM python:3.12.8-slim-bookworm

WORKDIR /app
COPY Makefile /app/Makefile
COPY src/mm /app/src/mm
COPY tests/test_mm_unit.py tests/test_mm_edge.py tests/test_mm_invariants.py /app/tests/

ENV PYTHONPATH=/app/src
RUN make test

CMD ["python", "-m", "mm", "--tape", "data/sample_tape.json"]
