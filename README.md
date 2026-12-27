# TCP RTT monitor

An independent Python implementation of application-level RTT measurement over TCP. Requires Python 3.9 or later; no third-party packages are needed. TCP itself remains reliable: the server's simulated drops omit application responses, not TCP packets.

## Architecture

```mermaid
flowchart LR
    C1["Client A<br/>window, timers and RTT estimator"]
    C2["Client B<br/>window, timers and RTT estimator"]

    subgraph Server["TCP server"]
        H["Connection handler per client<br/>HELLO, PING and STATS"]
        W["Concurrent PING workers<br/>delay and response dropping"]
        L["CSV write lock"]
        H -->|Schedule PING| W
        W -->|PONG via per-connection send lock| H
        H -->|Validate STATS| L
    end

    C1 <-->|"TCP: HELLO / WELCOME, PING / PONG, STATS / STATS_OK"| H
    C2 <-->|TCP protocol| H
    L -->|Append session| CSV[("results.csv")]
    CSV -->|Read on request| HTTP["Local dashboard HTTP server"]
    HTTP <-->|"Page and data; refresh every 5 seconds"| Browser["Web browser"]
```

Each client tracks its own outstanding requests, timers and RTT estimates. The server creates a handler for each TCP connection and separate workers for PING responses; a per-connection lock prevents responses from interleaving. Validated statistics are appended under a shared CSV lock. The dashboard serves a page and CSV data over local HTTP; the browser requests fresh data every five seconds.

## Run

From this directory, in separate terminals:

```console
python server.py --port 5000 --min-delay 10 --max-delay 100 --drop-rate 0.15
python client.py c1 100 --host 127.0.0.1 --port 5000 --window 4 --retries 3
python dashboard.py --port 8000
```

Open http://127.0.0.1:8000/. The dashboard reads `results.csv` in the current directory and refreshes every five seconds; use `--csv PATH` on both the server and dashboard to select another file. Multiple clients can run simultaneously. The client identifier must contain no whitespace; the request count must be at least 20. `--window` limits outstanding distinct requests. `--retries` is the maximum number of retransmissions after the initial send. Delay bounds are milliseconds, while drop rate is a probability from 0 to 1. Use `--help` for the available options. Stop each process with Ctrl+C.

## Protocol and measurements

Messages are UTF-8 lines terminated by `\n`. The client sends `HELLO id`, receives `WELCOME id session`, sends `PING sequence attempt`, and accepts `PONG sequence attempt`. The server can process a client's requests concurrently and send responses out of order. When all requests succeed or exhaust their retries, the client sends `STATS` followed by a one-line JSON object; after writing the row the server sends `STATS_OK session`.

Each request has its own send time and deadline; an expired request is retransmitted subject to its retry limit. The current timeout starts at 1,000 ms. On the first valid RTT sample R, EstimatedRTT = R and DevRTT = R/2. For later samples, EstimatedRTT = 0.875 × EstimatedRTT + 0.125 × SampleRTT; DevRTT = 0.75 × DevRTT + 0.25 × |SampleRTT − updated EstimatedRTT|. TimeoutInterval = EstimatedRTT + 4 × DevRTT. Each expiration doubles that request's previous interval for its next attempt. The shared timeout for new requests is raised to at least that doubled interval, so simultaneous expirations of requests with the same interval do not multiply it repeatedly. A valid RTT sample recalculates the shared timeout; existing deadlines and retry intervals are unchanged. A response observed at or after its request's deadline is handled after that expiration. Complete lines from the same socket read share its monotonic observation time; a fragmented line is observed when its terminating newline is read. Buffered lines are processed in order with their original observation times. This is a user-space read timestamp, not a kernel packet-arrival timestamp: scheduler delays or data waiting unread in the socket can make a response appear later than its network arrival.

Karn's algorithm excludes any request that has been retransmitted from RTT sampling, including an eventual reply to its first attempt. The first valid response to an outstanding request succeeds; later duplicate responses are ignored. Loss means a distinct request exhausted all attempts. Packet loss rate is lost/total × 100. Jitter is the average absolute difference between consecutive valid samples sorted by sequence number. Unavailable RTT statistics are JSON null / empty CSV cells.

## Server error codes

Errors on the TCP connection retain the exact format `ERROR <error_code>\n`. The client and server add a short explanation **only in their terminal logs**; it is not sent as part of the protocol. Unknown codes are displayed as received.

| Code | When it occurs |
|---|---|
| `INVALID_UTF8` | The message cannot be decoded as UTF-8. |
| `ALREADY_INITIALIZED` | The connection sends another HELLO after a successful handshake. |
| `INVALID_HELLO` | HELLO has no client ID, or the ID contains whitespace. |
| `HELLO_REQUIRED` | PING or STATS arrives before a successful HELLO. |
| `INVALID_PING` | PING does not contain exactly two positive ASCII integer fields: sequence and attempt. |
| `SESSION_COMPLETE` | PING or STATS is received after statistics for the session were saved. |
| `SERVER_BUSY` | The connection already has the maximum number of pending PONG workers. |
| `INVALID_STATS` | STATS is not valid JSON, has missing or extra fields, mismatched identities, or inconsistent values. |
| `SAVE_FAILED` | The server could not append statistics to CSV, including when its header is incompatible. |
| `INVALID_COMMAND` | The message has an unrecognized or missing command. |
| `LINE_TOO_LONG` | A message exceeds 65,536 bytes; the server then closes the connection. |

## Tests

```console
python -m unittest discover -s tests -v
```

To run the test modules separately and save their output, use `python tests/run_all.py`. See [tests/README.md](tests/README.md) for details.

## Experiments

Run all seven scenarios with `python experiments/run_all.py`, or run them individually as described in [experiments/README.md](experiments/README.md). Results are generated by actual runs and vary with random delays and drops. The server cannot guarantee that a peer has received an acknowledgement after a sudden network failure.
