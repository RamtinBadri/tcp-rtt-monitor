# Experiments

Run from the project root using Python 3.9 or later; no packages are needed. Each command starts its own server on an available localhost port, runs the scenario, and stops only that server.

To run all seven experiments sequentially:

```console
python experiments/run_all.py
```

The script prints each experiment's output and a final success/failure summary. It continues to the next experiment if one fails and exits with a nonzero status if any failed. Each experiment still creates its own numbered output directory. You can also run them individually:

```console
python experiments/01_concurrent.py
python experiments/02_window.py
python experiments/03_delay.py
python experiments/04_drop.py
python experiments/05_late.py
python experiments/06_disconnect.py
python experiments/07_malformed.py
```

1. Five simultaneous clients, window 4, delays 10–40 ms.
2. Two simultaneous clients, window 1 versus 10, delays 10–40 ms. Compare their printed elapsed times and CSV statistics; concurrency and random delays affect the comparison.
3. Window 10, delays 10–200 ms.
4. Window 10, 30% probability of omitting each response. This is not necessarily 30% final loss because requests can be retried.
5. Window 10, fixed 1100 ms delay, exceeding the initial 1000 ms timeout. Client logs show timeouts, retransmissions and Karn's algorithm.
6. A client handshakes, sends a PING and disconnects before its delayed response.
7. A client handshakes and sends malformed PING and STATS messages, checking the server error responses.

Each invocation creates a numbered directory under `experiments/output/`, such as `concurrent-run-1` and `concurrent-run-2`. Existing outputs, the root `results.csv`, and `experiment_log.json` are not overwritten. The printed output directory contains `server.log` and, for completed measurement clients, client logs and `results.csv`. Runs can take several seconds, especially with timeouts and retries. Random delays and drops mean results vary.

For experiments 1–5, copy the dashboard command printed by the script, or run the following with the actual directory name substituted:

```console
python dashboard.py --csv "experiments/output/<run-directory>/results.csv"
```

Open http://127.0.0.1:8000/ and screenshot it. Stop the dashboard with Ctrl+C before starting it for another run (or choose another `--port`).

Experiments 6 and 7 cannot produce dashboard rows: the server writes a row only after receiving valid completed STATS, which these intentionally do not submit. Screenshot their terminal output and `server.log` instead; do not present another run's dashboard as their results.
