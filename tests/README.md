# Tests

Run every test file sequentially from the project directory:

```sh
python tests/run_all.py
```

Or run a single file:

```sh
python tests/test_client.py
python tests/test_integration.py
python tests/test_server.py
```

Each direct run creates a numbered directory under `tests/output/`, without overwriting earlier runs. It contains `test.log` and `test_results.csv` (pass/fail status for each test). The server tests also preserve the actual measurement CSV from the end-to-end test and the disconnect server log. The other tests use mocks or test protocol behavior and do not produce measurement CSVs. The test-results CSV is not a dashboard data file.

The all-tests runner continues after a failed file and exits with a nonzero status if any file fails. Tests start any servers they need themselves. Standard `python -m unittest discover -s tests -v` also works, but does not save these output files.

`run_experiments.py` is an older experiment script, not part of the test runner; use `experiments/run_all.py` for the seven homework experiments.
