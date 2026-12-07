# anonlink

`__init__.py` is adapted from [anonlink](https://github.com/data61/anonlink) by CSIRO's Data61. anonlink is available under the Apache License 2.0.

Adapted portions include `concurrency.py` (`split_to_chunks`) and `solving/_multiparty_solving_python.py` (`probabilistic_greedy_solve_python`):

- `split_to_chunks` gives each chunk as a tuple of dataset numbers and record ranges, instead of a list of dictionaries.
- `probabilistic_greedy_solve` takes the candidate pairs without checking their shape. anonlink's compiled version of the same algorithm is left out.
- The solver keeps its state in a small class, with a method for each case. Names, comments and type hints are changed. The rest of anonlink is left out.
