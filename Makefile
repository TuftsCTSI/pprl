.PHONY: help test test-all update-fixtures report try demo reset bench pins pins-upgrade audit clean

help:
	@echo
	@echo "Simulations:"
	@echo "  make demo [SIZE=medium|large] [MESSY=1] [KEEP=1]  Simulate a full PPRL run"
	@echo "  make try [COMMAND=hash | CASE=hash/12]            Simulate a scenario, or show list"
	@echo "  make reset                                        Delete everything in build/playground"
	@echo
	@echo "Testing:"
	@echo "  make test                                         Run the basic test suite"
	@echo "  make test-all                                     Run all tests"
	@echo "  make update-fixtures                              Make current output the new standard"
	@echo "  make bench                                        Measure time and memory usage"
	@echo
	@echo "Maintenance:"
	@echo "  make report                                       Write build/input-handling.md"
	@echo "  make pins                                         Record exact current package versions"
	@echo "  make pins-upgrade                                 Record exact latest package versions"
	@echo "  make audit                                        Check for known vulnerabilities"
	@echo "  make clean                                        Delete ignored files"
	@echo

test:
	uv run pytest

test-all:
	uv run pytest -m "extended or not extended"

update-fixtures:
	UPDATE_FIXTURES=1 uv run pytest -m "extended or not extended"

report:
	uv run python -m tests.usability_cases

try:
ifdef CASE
	@uv run python -m tests.playground try $(CASE)
else
	@uv run python -m tests.playground list $(COMMAND)
endif

demo:
	@uv run python -m tests.playground demo --size $(or $(SIZE),small) $(if $(MESSY),--messy) $(if $(KEEP),--keep)

reset:
	@uv run python -m tests.playground reset

pins:
	uv run --frozen python -m tests.pins

pins-upgrade:
	uv run --frozen python -m tests.pins --upgrade

audit:
	uv audit --preview-features audit-command

# Each run is saved in build/benchmarks/
bench:
	uv run pytest tests/benchmarks -q -p no:cacheprovider -n 0 \
		--benchmark-autosave \
		--benchmark-json=build/benchmarks/latest.json
	uv run python -m tests.benchmarks.report build/benchmarks/latest.json

clean:
	git clean -fdX
