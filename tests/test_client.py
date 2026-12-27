import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from client import Estimator, LineSocket


class EstimatorTests(unittest.TestCase):
    def test_initialization_and_updated_estimate_in_deviation(self):
        e = Estimator()
        self.assertEqual(e.timeout, 1000)
        self.assertIsNone(e.estimated)
        e.sample(100)
        self.assertEqual((e.estimated, e.deviation, e.timeout), (100, 50, 300))
        e.sample(140)
        self.assertEqual(e.estimated, 105)
        self.assertEqual(e.deviation, 46.25)
        self.assertEqual(e.timeout, 290)

    def test_concurrent_expirations_do_not_compound(self):
        e = Estimator()
        for _ in range(10):
            e.expire(1000)
        self.assertEqual(e.timeout, 2000)
        e.expire(2000)
        self.assertEqual(e.timeout, 4000)
        e.sample(100)
        self.assertEqual(e.timeout, 300)


class StreamTests(unittest.TestCase):
    def test_fragment_completion_and_coalesced_read_timestamps(self):
        sock = unittest.mock.Mock()
        sock.recv.side_effect = [b'PONG 1', b' 1\nPONG 2 1\n']
        with patch('client.select.select', return_value=([sock], [], [])), \
             patch('client.time.monotonic', side_effect=[0, 0, 0.4, 0.4, 0.9, 2]):
            stream = LineSocket(sock)
            self.assertEqual(stream.receive(1), ('PONG 1 1', 0.9))
            self.assertEqual(stream.receive(0), ('PONG 2 1', 0.9))

    def test_fragmented_and_coalesced_messages(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        s = LineSocket(left)
        right.sendall(b'PONG 1')
        self.assertIsNone(s.receive(0.01))
        right.sendall(b' 1\nPONG 2 1\n')
        first = s.receive(1)
        second = s.receive(0)
        self.assertEqual(first[0], 'PONG 1 1')
        self.assertEqual(second[0], 'PONG 2 1')
        self.assertEqual(first[1], second[1])


if __name__ == '__main__':
    from test_output import run
    sys.exit(run(sys.modules[__name__]))
