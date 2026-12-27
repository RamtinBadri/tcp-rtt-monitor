"""Helpers for the seven independent localhost experiments."""
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def output_dir(name):
    parent = ROOT / 'experiments' / 'output'
    parent.mkdir(exist_ok=True)
    run = 1
    while True:
        path = parent / f'{name}-run-{run}'
        try:
            path.mkdir()
            break
        except FileExistsError:
            run += 1
    print(f'Output directory: {path}', flush=True)
    return path


@contextmanager
def server(output, low=10, high=40, drop=0):
    # A file, rather than a pipe, prevents verbose server output from blocking it.
    log_path = output / 'server.log'
    with log_path.open('w', encoding='utf-8') as log:
        proc = subprocess.Popen([sys.executable, '-u', str(ROOT / 'server.py'),
                                 '--host', '127.0.0.1', '--port', '0',
                                 '--min-delay', str(low), '--max-delay', str(high),
                                 '--drop-rate', str(drop), '--csv', str(output / 'results.csv')],
                                stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 10
            while True:
                text = log_path.read_text(encoding='utf-8')
                line = text.splitlines()[0] if text else ''
                if line.startswith('Listening on 127.0.0.1:'):
                    port = int(line.rsplit(':', 1)[1])
                    break
                if proc.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError(f'Server failed to start: {text}')
                time.sleep(0.05)
            yield port
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def run_clients(name, windows, low=10, high=40, drop=0):
    output = output_dir(name)
    with server(output, low, high, drop) as port:
        def run(item):
            index, window = item
            client_id = f'{name}_{index}_w{window}'
            start = time.monotonic()
            result = subprocess.run([sys.executable, str(ROOT / 'client.py'), client_id, '20',
                                     '--port', str(port), '--window', str(window), '--retries', '2'],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, timeout=120)
            (output / f'{client_id}.log').write_text(result.stdout, encoding='utf-8')
            print(f'{client_id}: exit={result.returncode}, elapsed={time.monotonic()-start:.3f}s', flush=True)
            if result.returncode:
                raise RuntimeError(f'{client_id} failed; see its log')
        with ThreadPoolExecutor(max_workers=len(windows)) as executor:
            list(executor.map(run, enumerate(windows, 1)))
    print(f'Dashboard: python dashboard.py --csv "{output / "results.csv"}"')


def exchange(sock, message):
    sock.sendall(message + b'\n')
    response = bytearray()
    while not response.endswith(b'\n'):
        chunk = sock.recv(1)
        if not chunk:
            raise ConnectionError('server closed before responding')
        response.extend(chunk)
    return response.decode('utf-8').strip()


def protocol_case(name):
    output = output_dir(name)
    delay = 5000 if name == 'disconnect' else 1000
    with server(output, low=delay, high=delay) as port:
        with socket.create_connection(('127.0.0.1', port), timeout=5) as sock:
            welcome = exchange(sock, f'HELLO {name}'.encode())
            print(welcome, flush=True)
            if not welcome.startswith(f'WELCOME {name} '):
                raise RuntimeError('Handshake failed')
            if name == 'disconnect':
                sock.sendall(b'PING 1 1\n')
                session_id = welcome.split()[2]
                marker = f'| PING 1 1 | client={name} | session={session_id}'
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    log_text = (output / 'server.log').read_text(encoding='utf-8')
                    if any(line.startswith('[RECV] ') and marker in line
                           for line in log_text.splitlines()):
                        break
                    time.sleep(0.01)
                else:
                    raise RuntimeError('Server did not confirm receipt of PING before the deadline')
                # Verify no reply arrived before closing; waiting for log visibility is not an ACK.
                sock.setblocking(False)
                try:
                    received = sock.recv(1)
                except BlockingIOError:
                    received = None
                finally:
                    sock.setblocking(True)
                if received is not None:
                    raise RuntimeError('Connection closed or reply arrived before disconnect')
                print('Server logged PING 1 1; closing before its delayed reply.', flush=True)
            else:
                for message, expected in [(b'PING bad', 'ERROR INVALID_PING'),
                                          (b'STATS {invalid}', 'ERROR INVALID_STATS')]:
                    reply = exchange(sock, message)
                    print(f'{message.decode()} -> {reply}', flush=True)
                    if reply != expected:
                        raise RuntimeError(f'Unexpected response: {reply}')
        # Allow the server to observe the close and record it before termination.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if '[DISCONNECTED]' in (output / 'server.log').read_text(encoding='utf-8'):
                break
            time.sleep(0.05)
        else:
            raise RuntimeError('Server did not log the disconnect')
    print('No CSV row: this connection did not submit valid STATS. See server.log for evidence.')
