"""Windowed application-level RTT measurements over a TCP byte stream."""
import argparse
import json
import math
import select
import socket
import time
from dataclasses import dataclass

from errors import describe_error


class Estimator:
    def __init__(self):
        self.estimated = None
        self.deviation = None
        self.timeout = 1000.0

    def sample(self, value):
        if self.estimated is None:
            self.estimated, self.deviation = value, value / 2
        else:
            self.estimated = 0.875 * self.estimated + 0.125 * value
            self.deviation = 0.75 * self.deviation + 0.25 * abs(value - self.estimated)
        self.timeout = self.estimated + 4 * self.deviation

    def expire(self, interval):
        self.timeout = max(self.timeout, interval * 2)


@dataclass
class Pending:
    attempt: int
    sent: float
    interval: float


class LineSocket:
    def __init__(self, sock):
        self.sock = sock
        self.buffer = b''
        self.lines = []

    def send(self, line):
        self.sock.sendall((line + '\n').encode('utf-8'))

    def receive(self, timeout):
        deadline = time.monotonic() + max(timeout, 0)
        while not self.lines:
            remaining = max(0, deadline - time.monotonic())
            readable, _, _ = select.select([self.sock], [], [], remaining)
            if not readable:
                return None
            chunk = self.sock.recv(65536)
            observed = time.monotonic()
            if not chunk:
                raise ConnectionError('server disconnected')
            self.buffer += chunk
            parts = self.buffer.split(b'\n')
            self.buffer = parts.pop()
            if any(len(part) > 1024 * 1024 for part in parts) or len(self.buffer) > 1024 * 1024:
                raise ValueError('server message too large')
            self.lines.extend((part.decode('utf-8'), observed) for part in parts)
        return self.lines.pop(0)


def measure(host, port, client_id, total, window, retries):
    estimator = Estimator()
    outstanding = {}
    samples = {}
    successful = lost = attempts = 0
    next_seq = 1
    start = time.monotonic()
    with socket.create_connection((host, port), timeout=10) as sock:
        sock.settimeout(None)
        stream = LineSocket(sock)
        stream.send(f'HELLO {client_id}')
        print(f'[SEND] HELLO {client_id}', flush=True)
        received = stream.receive(10)
        welcome = received[0] if received is not None else None
        if welcome is not None:
            print(f'[RECV] {describe_error(welcome)}', flush=True)
        parts = welcome.split() if welcome else []
        if len(parts) != 3 or parts[:2] != ['WELCOME', client_id]:
            raise RuntimeError(f'invalid handshake: {welcome!r}')
        session = parts[2]

        def transmit(seq, attempt, interval=None):
            nonlocal attempts
            interval = max(estimator.timeout if interval is None else interval, 0.001)
            stream.send(f'PING {seq} {attempt}')
            outstanding[seq] = Pending(attempt, time.monotonic(), interval)
            attempts += 1
            print(f'[SEND] PING {seq} {attempt} | timeout={interval:.2f} ms | in flight={len(outstanding)}/{window}', flush=True)

        while next_seq <= total or outstanding:
            while next_seq <= total and len(outstanding) < window:
                transmit(next_seq, 1)
                next_seq += 1
            now = time.monotonic()
            wait = min(max(0, p.sent + p.interval / 1000 - now) for p in outstanding.values())
            received = stream.receive(wait)
            line, now = received if received is not None else (None, time.monotonic())
            # Process deadlines in observation order, including for buffered lines.
            # A reply observed exactly at its deadline loses to the timeout.
            for seq, pending in list(outstanding.items()):
                if now >= pending.sent + pending.interval / 1000:
                    estimator.expire(pending.interval)
                    next_interval = pending.interval * 2
                    print(f'[TIMEOUT] seq={seq} attempt={pending.attempt} | next timeout={next_interval:.2f} ms', flush=True)
                    if pending.attempt <= retries:
                        transmit(seq, pending.attempt + 1, next_interval)
                    else:
                        del outstanding[seq]
                        lost += 1
                        print(f'[LOST] seq={seq} | attempts={pending.attempt}', flush=True)
            if line is not None:
                print(f'[RECV] {describe_error(line)}', flush=True)
                fields = line.split()
                if len(fields) == 3 and fields[0] == 'PONG':
                    try:
                        seq, attempt = int(fields[1]), int(fields[2])
                    except ValueError:
                        print(f'[SKIP] malformed PONG: {line}', flush=True)
                    else:
                        pending = outstanding.get(seq)
                        if pending and 1 <= attempt <= pending.attempt:
                            successful += 1
                            del outstanding[seq]
                            if pending.attempt == 1:
                                sample = (now - pending.sent) * 1000
                                samples[seq] = sample
                                estimator.sample(sample)
                                print(f'[RTT]  seq={seq} | sample={sample:.2f} ms | estimated={estimator.estimated:.2f} ms | deviation={estimator.deviation:.2f} ms | timeout={estimator.timeout:.2f} ms', flush=True)
                            else:
                                print(f'[KARN] seq={seq} succeeded after retransmission; RTT sample skipped', flush=True)
                        else:
                            print(f'[SKIP] PONG {seq} {attempt} is stale or unexpected', flush=True)
                elif fields and fields[0] == 'ERROR':
                    raise RuntimeError(f'server: {line}')
        ordered = [samples[k] for k in sorted(samples)]
        differences = [abs(b - a) for a, b in zip(ordered, ordered[1:])]
        stats = dict(client_id=client_id, session_id=session, total_pings=total,
                     successful_pings=successful, lost_pings=lost, total_attempts=attempts,
                     retransmissions=attempts-total, packet_loss_rate=100 * lost / total,
                     valid_rtt_samples=len(ordered),
                     avg_rtt_ms=sum(ordered)/len(ordered) if ordered else None,
                     min_rtt_ms=min(ordered) if ordered else None,
                     max_rtt_ms=max(ordered) if ordered else None,
                     jitter_ms=sum(differences)/len(differences) if differences else None,
                     estimated_rtt_ms=estimator.estimated, dev_rtt_ms=estimator.deviation,
                     timeout_ms=estimator.timeout)
        stats_message = 'STATS ' + json.dumps(stats, separators=(',', ':'), allow_nan=False)
        stream.send(stats_message)
        print(f'[SEND] {stats_message}', flush=True)
        # Ignore late PONGs while waiting for the statistics acknowledgement.
        deadline = time.monotonic() + 10
        while True:
            received = stream.receive(max(0, deadline - time.monotonic()))
            line = received[0] if received is not None else None
            if line is not None:
                print(f'[RECV] {describe_error(line)}', flush=True)
            if line == f'STATS_OK {session}':
                break
            if line is None or line.startswith('ERROR '):
                raise RuntimeError(f'statistics not acknowledged: {line!r}')
        print(f'[DONE] success={successful}/{total} | lost={lost} | retransmissions={attempts-total} | elapsed={time.monotonic()-start:.3f} s', flush=True)
        return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('client_id')
    parser.add_argument('count', type=int, help='number of distinct PINGs (minimum 20)')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=5000)
    parser.add_argument('--window', type=int, default=1)
    parser.add_argument('--retries', type=int, default=3, help='retransmissions allowed per request')
    args = parser.parse_args()
    if not args.client_id or any(c.isspace() for c in args.client_id):
        parser.error('client_id must be nonempty and contain no whitespace')
    if args.count < 20 or args.window < 1 or args.retries < 0 or not 1 <= args.port <= 65535:
        parser.error('count must be >= 20, window >= 1, retries >= 0, and port valid')
    try:
        measure(args.host, args.port, args.client_id, args.count, args.window, args.retries)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f'client error: {exc}\n')


if __name__ == '__main__':
    main()
