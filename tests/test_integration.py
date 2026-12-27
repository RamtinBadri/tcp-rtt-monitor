import contextlib
import io
import json
import socket
import threading
import time
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from client import measure


class ClientIntegrationTests(unittest.TestCase):
    def test_deadline_and_malformed_pong(self):
        class Clock:
            now = 0.0

            def monotonic(self):
                return self.now

        class FakeSocket:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def settimeout(self, value):
                pass

        class FakeStream:
            def __init__(self, sock):
                self.sent = []
                self.responses = iter([
                    (0, 'WELCOME test session'),
                    (1, 'PONG 1 1'),       # Exactly at the first deadline.
                    (3, 'PONG invalid 1'), # At the retransmission deadline.
                    (3, 'PONG 2 1'),
                    (3, 'STATS_OK session'),
                ])

            def send(self, line):
                self.sent.append(line)

            def receive(self, timeout):
                clock.now, response = next(self.responses)
                return response, clock.now

        clock = Clock()
        with patch('client.time.monotonic', clock.monotonic), \
             patch('client.socket.create_connection', return_value=FakeSocket()), \
             patch('client.LineSocket', FakeStream), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            stats = measure('localhost', 5000, 'test', 2, 1, 1)

        self.assertIn('[TIMEOUT] seq=1 attempt=1', output.getvalue())
        self.assertIn('[KARN] seq=1', output.getvalue())
        self.assertIn('[TIMEOUT] seq=2 attempt=1', output.getvalue())
        self.assertIn('[SKIP] malformed PONG', output.getvalue())
        self.assertEqual(stats['successful_pings'], 2)
        self.assertEqual(stats['retransmissions'], 2)
        self.assertEqual(stats['valid_rtt_samples'], 0)

    def test_buffered_replies_keep_read_time_across_deadline(self):
        class Clock:
            now = 0.0

            def monotonic(self):
                return self.now

        class FakeSocket:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def settimeout(self, value):
                pass

        class FakeStream:
            def __init__(self, sock):
                self.responses = iter([
                    ('WELCOME test session', 0),
                    ('PONG 1 1', 0.9),
                    ('PONG 2 1', 0.9),
                    ('STATS_OK session', 1.2),
                ])

            def send(self, line):
                pass

            def receive(self, timeout):
                line, observed = next(self.responses)
                clock.now = 1.2 if line.startswith('PONG 2') else observed
                return line, observed

        clock = Clock()
        with patch('client.time.monotonic', clock.monotonic), \
             patch('client.socket.create_connection', return_value=FakeSocket()), \
             patch('client.LineSocket', FakeStream), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            stats = measure('localhost', 5000, 'test', 2, 2, 1)
        self.assertNotIn('[TIMEOUT]', output.getvalue())
        self.assertEqual(stats['valid_rtt_samples'], 2)
        self.assertEqual(stats['retransmissions'], 0)
        self.assertAlmostEqual(stats['avg_rtt_ms'], 900)

    def test_concurrent_expirations_use_per_request_backoff(self):
        class Clock:
            now = 0.0

            def monotonic(self):
                return self.now

        class FakeSocket:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def settimeout(self, value):
                pass

        class FakeStream:
            def __init__(self, sock):
                self.responses = iter([('WELCOME test session', 0)] +
                    [(f'PONG {i} 1', 1.1) for i in range(1, 11)] +
                    [('STATS_OK session', 1.1)])

            def send(self, line):
                pass

            def receive(self, timeout):
                line, clock.now = next(self.responses)
                return line, clock.now

        clock = Clock()
        with patch('client.time.monotonic', clock.monotonic), \
             patch('client.socket.create_connection', return_value=FakeSocket()), \
             patch('client.LineSocket', FakeStream), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            stats = measure('localhost', 5000, 'test', 10, 10, 1)
        self.assertEqual(stats['retransmissions'], 10)
        self.assertEqual(stats['valid_rtt_samples'], 0)
        self.assertEqual(stats['timeout_ms'], 2000)
        self.assertEqual(output.getvalue().count('next timeout=2000.00 ms'), 10)

    def test_out_of_order_duplicate_and_fragmented_replies(self):
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        port = listener.getsockname()[1]
        failures = []
        captured = []

        def fake_server():
            try:
                with listener, listener.accept()[0] as conn:
                    f = conn.makefile('rb')
                    self.assertEqual(f.readline(), b'HELLO test\n')
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    conn.sendall(b'WELCOME test ses')
                    conn.sendall(b'sion\n')
                    for _ in range(10):
                        one = f.readline().decode().strip().split()
                        two = f.readline().decode().strip().split()
                        time.sleep(0.01)
                        reply = f'PONG {two[1]} 1\nPONG {one[1]} 1\nPONG {one[1]} 1\n'
                        conn.sendall(reply.encode())
                    stats = f.readline().decode().strip()
                    self.assertTrue(stats.startswith('STATS '))
                    captured.append(json.loads(stats[6:]))
                    conn.sendall(b'STATS_OK session\n')
            except BaseException as exc:
                failures.append(exc)

        thread = threading.Thread(target=fake_server, daemon=True)
        thread.start()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            stats = measure('127.0.0.1', port, 'test', 20, 2, 0)
        for message in ('[SEND] HELLO test', '[RECV] WELCOME test session',
                        '[SEND] PING ', '[RECV] PONG ', '[SEND] STATS ',
                        '[RECV] STATS_OK session'):
            self.assertIn(message, output.getvalue())
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertFalse(failures, failures)
        self.assertEqual(stats, captured[0])
        self.assertEqual(stats['successful_pings'], 20)
        self.assertEqual(stats['valid_rtt_samples'], 20)
        self.assertEqual(stats['total_attempts'], 20)


if __name__ == '__main__':
    from test_output import run
    sys.exit(run(sys.modules[__name__]))
