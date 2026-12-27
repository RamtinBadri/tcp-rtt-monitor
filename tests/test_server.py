import argparse
import csv
import json
import os
import shutil
import socket
import tempfile
import threading
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import RTTServer
from client import measure
from errors import ERROR_DESCRIPTIONS, describe_error
import contextlib
import io
import sys
import time
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'experiments'))
import common
from server import log


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'results.csv'
        args = argparse.Namespace(csv=str(self.path), min_delay=10, max_delay=30, drop_rate=0)
        self.server = RTTServer(('127.0.0.1', 0), args)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.close_connections()
        self.server.server_close()
        self.thread.join()
        output = os.environ.get('RTT_TEST_OUTPUT')
        if output and self.path.exists():
            shutil.copy2(self.path, Path(output) / f'{self._testMethodName}-results.csv')
        self.tmp.cleanup()

    def test_end_to_end_and_csv(self):
        with contextlib.redirect_stdout(io.StringIO()):
            stats = measure('127.0.0.1', self.port, 'integration', 20, 4, 2)
        with self.path.open(newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['session_id'], stats['session_id'])
        self.assertEqual(stats['successful_pings'], 20)
        self.assertGreater(stats['valid_rtt_samples'], 0)

    def test_error_descriptions_and_wire_format(self):
        self.assertIn('Send a valid HELLO', describe_error('ERROR HELLO_REQUIRED'))
        self.assertEqual(describe_error('ERROR UNKNOWN_CODE'), 'ERROR UNKNOWN_CODE')
        self.assertEqual(describe_error('PONG 1 1'), 'PONG 1 1')
        self.assertTrue(all(ERROR_DESCRIPTIONS.values()))
        logged = threading.Event()
        messages = []

        def capture(message):
            messages.append(message)
            if 'ERROR HELLO_REQUIRED | Send a valid HELLO' in message:
                logged.set()

        with mock.patch('server.log', side_effect=capture):
            with socket.create_connection(('127.0.0.1', self.port)) as sock:
                sock.sendall(b'PING 1 1\n')
                self.assertEqual(sock.makefile('rb').readline(), b'ERROR HELLO_REQUIRED\n')
                self.assertTrue(logged.wait(2), messages)

    def test_invalid_messages_and_disconnect_do_not_save(self):
        with socket.create_connection(('127.0.0.1', self.port)) as sock:
            f = sock.makefile('rb')
            sock.sendall(b'PING 1 1\nHELLO user\nSTATS {oops}\n')
            self.assertEqual(f.readline(), b'ERROR HELLO_REQUIRED\n')
            self.assertTrue(f.readline().startswith(b'WELCOME user '))
            self.assertEqual(f.readline(), b'ERROR INVALID_STATS\n')
        self.assertFalse(self.path.exists())


class LoggingTests(unittest.TestCase):
    def test_log_lines_are_atomic_under_concurrency(self):
        class SlowStream(io.StringIO):
            def write(self, text):
                for character in text:
                    super().write(character)
                    time.sleep(0.00001)
                return len(text)

        output = SlowStream()
        messages = [f'[ENTRY] thread-{i}' for i in range(30)]
        with contextlib.redirect_stdout(output):
            threads = [threading.Thread(target=log, args=(message,)) for message in messages]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertCountEqual(output.getvalue().splitlines(), messages)

    def test_disconnect_scenario_logs_received_ping_before_disconnect(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with mock.patch.object(common, 'output_dir', return_value=output):
                common.protocol_case('disconnect')
            lines = (output / 'server.log').read_text(encoding='utf-8').splitlines()
            if os.environ.get('RTT_TEST_OUTPUT'):
                shutil.copy2(output / 'server.log', Path(os.environ['RTT_TEST_OUTPUT']) / 'disconnect-server.log')
            receive = next(i for i, line in enumerate(lines) if line.startswith('[RECV] ') and '| PING 1 1 | client=disconnect | session=' in line)
            disconnect = next(i for i, line in enumerate(lines) if line.startswith('[DISCONNECTED]') and 'client=disconnect' in line)
            self.assertLess(receive, disconnect)
            self.assertFalse(any(' | PONG 1 1' in line for line in lines))
            self.assertFalse((output / 'results.csv').exists())


if __name__ == '__main__':
    from test_output import run
    sys.exit(run(sys.modules[__name__]))
