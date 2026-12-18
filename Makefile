.PHONY: help synth sweep test update-fixtures coverage coverage-report mutate report try demo reset bench pins pins-upgrade audit clean

help:
	@echo
	@echo "Simulations:"
	@echo "  make demo [SIZE=medium|large] [MESSY=1] [KEEP=1]  Simulate a full PPRL run"
	@echo "  make try [COMMAND=hash | CASE=hash/12]            Simulate a scenario, or show list"
	@echo "  make reset                                        Delete everything in build/playground"
	@echo
	@echo "Choosing a project's settings:"
	@echo "  make synth FILE=...                               Generate synthetic data from a scenario"
	@echo "  make sweep FILE=...                               Evaluate parameters on synthetic data"
	@echo
	@echo "Testing:"
	@echo "  make test                                         Run all tests"
	@echo "  make update-fixtures                              Make current output the new standard"
	@echo "  make bench                                        Measure time and memory usage"
	@echo "  make coverage                                     Measure what the tests run, in build/coverage"
	@echo "  make mutate MODULE=_locking [TESTS=...]           Verify that tests detect changes to a module"
	@echo
	@echo "Maintenance:"
	@echo "  make report                                       Write build/input-handling.md"
	@echo "  make pins                                         Record exact current package versions"
	@echo "  make pins-upgrade                                 Record exact latest package versions"
	@echo "  make audit                                        Check for known vulnerabilities"
	@echo "  make clean                                        Delete ignored files"
	@echo

# FILE is a scenario (such as synth.yml) or a sweep's settings (sweep.yml).
# The output goes in the folder that holds it.
synth sweep:
	@uv run python -m tools.$@ $(if $(FILE),"$(FILE)")

test:
	uv run pytest

update-fixtures:
	UPDATE_FIXTURES=1 uv run pytest

# The modules that lock, read, link and destroy files, which the tests must
# cover in full
CRITICAL = src/pprl_kit/_destroy.py,src/pprl_kit/_encoding.py,src/pprl_kit/_link.py,src/pprl_kit/_locking.py,src/pprl_kit/_pprl_file.py

coverage:
	uv run pytest --cov --cov-report= --cov-fail-under=0
	$(MAKE) --no-print-directory coverage-report

# Report on the data in build/coverage, and check both floors
coverage-report:
	uv run coverage html -q
	uv run coverage report
	uv run coverage report --include="$(CRITICAL)" --fail-under=100

# Changes MODULE in small ways, shows each change that no test noticed, and
# fails if there is any. TESTS names the test files to use. The results stay
# in build/mutants/MODULE. See tests/mutation.py.
MUTATION = uv run --group mutation python tests/mutation.py --module $(MODULE) $(if $(TESTS),--tests "$(TESTS)" )

mutate:
	$(if $(MODULE),,$(error Give the module to change, such as make mutate MODULE=_locking))
	$(MUTATION) run
	@echo
	@$(MUTATION) report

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
