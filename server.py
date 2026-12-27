"""Concurrent newline-delimited TCP RTT monitor server (Python standard library)."""

import argparse
import csv
import json
import math
import os
import random
import select
import socket
import socketserver
import threading
import uuid

from errors import describe_error

COLUMNS = (
    "client_id", "session_id", "total_pings", "successful_pings", "lost_pings",
    "total_attempts", "retransmissions", "packet_loss_rate", "valid_rtt_samples",
    "avg_rtt_ms", "min_rtt_ms", "max_rtt_ms", "jitter_ms", "estimated_rtt_ms",
    "dev_rtt_ms", "timeout_ms",
)
COUNTS = ("total_pings", "successful_pings", "lost_pings", "total_attempts",
          "retransmissions", "valid_rtt_samples")
METRICS = ("avg_rtt_ms", "min_rtt_ms", "max_rtt_ms", "jitter_ms",
           "estimated_rtt_ms", "dev_rtt_ms", "timeout_ms")
MAX_LINE = 65536
LOG_LOCK = threading.Lock()


def log(message):
    """Write each server log entry atomically across handler threads."""
    with LOG_LOCK:
        print(message, flush=True)


def valid_stats(data, client_id, session_id):
    """Check schema, identities and invariants without inventing RTT samples."""
    if not isinstance(data, dict) or set(data) != set(COLUMNS):
        return False
    if data['client_id'] != client_id or data['session_id'] != session_id:
        return False
    if any(type(data[k]) is not int or data[k] < 0 for k in COUNTS):
        return False
    for key in ('packet_loss_rate',) + METRICS:
        value = data[key]
        if value is None and key in METRICS:
            continue
        if type(value) not in (int, float):
            return False
        try:
            if not math.isfinite(value) or value < 0:
                return False
        except OverflowError:
            return False
    total, success, lost = (data[k] for k in ('total_pings', 'successful_pings', 'lost_pings'))
    attempts, retries, samples = (data[k] for k in ('total_attempts', 'retransmissions', 'valid_rtt_samples'))
    if total != success + lost or attempts < total or retries != attempts - total or samples > success:
        return False
    expected_loss = lost / total * 100 if total else 0
    if not math.isclose(data['packet_loss_rate'], expected_loss, rel_tol=1e-4, abs_tol=0.01):
        return False
    avg, minimum, maximum, jitter = (data[k] for k in ('avg_rtt_ms', 'min_rtt_ms', 'max_rtt_ms', 'jitter_ms'))
    if samples == 0:
        if any(value is not None for value in (avg, minimum, maximum, jitter)):
            return False
    else:
        if any(value is None for value in (avg, minimum, maximum)) or not minimum <= avg <= maximum:
            return False
        if (samples < 2) != (jitter is None):
            return False
    return True


def parse_json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate key')
            result[key] = value
        return result
    return json.loads(text, object_pairs_hook=pairs,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))


class RTTServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = False
    block_on_close = True

    def __init__(self, address, args):
        self.args = args
        self.csv_lock = threading.Lock()
        self.connections_lock = threading.Lock()
        self.connections = set()
        self.stopping = threading.Event()
        super().__init__(address, RTTHandler)

    def save(self, data):
        with self.csv_lock:
            # Refuse to append to an incompatible existing file.
            if os.path.exists(self.args.csv) and os.path.getsize(self.args.csv):
                with open(self.args.csv, newline='', encoding='utf-8') as file:
                    if next(csv.reader(file), None) != list(COLUMNS):
                        raise ValueError('incompatible CSV header')
            with open(self.args.csv, 'a', newline='', encoding='utf-8') as file:
                writer = csv.DictWriter(file, fieldnames=COLUMNS)
                if file.tell() == 0:
                    writer.writeheader()
                writer.writerow(data)
                file.flush()

    def close_connections(self):
        self.stopping.set()
        with self.connections_lock:
            connections = list(self.connections)
        for conn in connections:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class RTTHandler(socketserver.BaseRequestHandler):
    def setup(self):
        self.write_lock = threading.Lock()
        self.closed = threading.Event()
        self.worker_slots = threading.BoundedSemaphore(1024)
        self.client_id = None
        self.session_id = None
        self.saved = False
        with self.server.connections_lock:
            self.server.connections.add(self.request)
        log(f'[CONNECTED] {self.client_address[0]}:{self.client_address[1]}')

    def send(self, message):
        with self.write_lock:
            if self.closed.is_set() or self.server.stopping.is_set():
                return False
            try:
                self.request.sendall((message + '\n').encode('utf-8'))
                log(f'[SEND] {self.client_address} | {describe_error(message)}')
                return True
            except OSError:
                self.closed.set()
                return False

    def pong(self, seq, attempt):
        try:
            if random.random() < self.server.args.drop_rate:
                log(f'[DROP] {self.client_address} | PONG {seq} {attempt}')
                return
            delay = random.uniform(self.server.args.min_delay, self.server.args.max_delay) / 1000
            if not self.closed.wait(delay) and not self.server.stopping.is_set():
                self.send(f'PONG {seq} {attempt}')
        finally:
            self.worker_slots.release()

    def disconnected(self):
        try:
            readable, _, _ = select.select([self.request], [], [], 0)
            return bool(readable) and not self.request.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def process(self, line):
        try:
            text = line.decode('utf-8')
        except UnicodeDecodeError:
            self.send('ERROR INVALID_UTF8')
            return
        command, sep, payload = text.partition(' ')
        if command == 'HELLO':
            if self.client_id is not None:
                self.send('ERROR ALREADY_INITIALIZED')
            elif not sep or not payload or any(c.isspace() for c in payload):
                self.send('ERROR INVALID_HELLO')
            else:
                self.client_id = payload
                self.session_id = uuid.uuid4().hex
                self.send(f'WELCOME {self.client_id} {self.session_id}')
        elif command == 'PING':
            if self.client_id is None:
                self.send('ERROR HELLO_REQUIRED')
                return
            parts = payload.split()
            if (not sep or len(parts) != 2 or
                    any(not part.isascii() or not part.isdecimal() or not part.strip('0')
                        for part in parts)):
                self.send('ERROR INVALID_PING')
            elif self.saved:
                self.send('ERROR SESSION_COMPLETE')
            elif not self.worker_slots.acquire(blocking=False):
                self.send('ERROR SERVER_BUSY')
            else:
                log(f'[RECV] {self.client_address} | PING {parts[0]} {parts[1]} | client={self.client_id} | session={self.session_id}')
                threading.Thread(target=self.pong, args=tuple(parts), daemon=True).start()
        elif command == 'STATS':
            if self.client_id is None:
                self.send('ERROR HELLO_REQUIRED')
                return
            if self.saved:
                self.send('ERROR SESSION_COMPLETE')
                return
            try:
                data = parse_json(payload) if sep else None
                if not valid_stats(data, self.client_id, self.session_id):
                    raise ValueError('invalid statistics')
            except (ValueError, TypeError, RecursionError):
                self.send('ERROR INVALID_STATS')
                return
            if self.disconnected():
                self.closed.set()
                return
            try:
                self.server.save(data)
            except (OSError, ValueError, csv.Error):
                self.send('ERROR SAVE_FAILED')
                return
            self.saved = True
            self.send(f'STATS_OK {self.session_id}')
        else:
            self.send('ERROR INVALID_COMMAND')

    def handle(self):
        buffer = bytearray()
        while not self.closed.is_set() and not self.server.stopping.is_set():
            try:
                chunk = self.request.recv(4096)
            except OSError:
                break
            if not chunk:
                break
            buffer.extend(chunk)
            while b'\n' in buffer:
                line, _, rest = buffer.partition(b'\n')
                buffer = bytearray(rest)
                if len(line) > MAX_LINE:
                    self.send('ERROR LINE_TOO_LONG')
                    return
                self.process(line)
            if len(buffer) > MAX_LINE:
                self.send('ERROR LINE_TOO_LONG')
                return

    def finish(self):
        self.closed.set()
        with self.server.connections_lock:
            self.server.connections.discard(self.request)
        identity = f' | client={self.client_id} | session={self.session_id}' if self.client_id is not None else ''
        log(f'[DISCONNECTED] {self.client_address[0]}:{self.client_address[1]}{identity}')


def nonnegative(value):
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError('must be a number')
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError('must be a finite nonnegative number')
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=5000)
    parser.add_argument('--min-delay', type=nonnegative, default=0, help='minimum delay in milliseconds')
    parser.add_argument('--max-delay', type=nonnegative, default=0, help='maximum delay in milliseconds')
    parser.add_argument('--drop-rate', type=nonnegative, default=0, help='probability of dropping a response, 0 to 1')
    parser.add_argument('--csv', default='results.csv', help='output CSV path')
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    if args.max_delay < args.min_delay:
        parser.error('--max-delay must be at least --min-delay')
    if args.drop_rate > 1:
        parser.error('--drop-rate must be between 0 and 1')
    with RTTServer((args.host, args.port), args) as server:
        log(f'Listening on {server.server_address[0]}:{server.server_address[1]}')
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
        finally:
            server.close_connections()


if __name__ == '__main__':
    main()
