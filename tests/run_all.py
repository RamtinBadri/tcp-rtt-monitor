"""Run each test file and save its output separately."""
import subprocess
import sys
from pathlib import Path


FILES = ('test_client.py', 'test_integration.py', 'test_server.py')


def main():
    directory = Path(__file__).resolve().parent
    results = []
    for name in FILES:
        print(f'\n=== {name} ===', flush=True)
        result = subprocess.run([sys.executable, '-u', str(directory / name)])
        results.append((name, result.returncode))
    print('\n=== Summary ===', flush=True)
    for name, code in results:
        print(f'{name}: {"OK" if code == 0 else f"FAILED (exit {code})"}', flush=True)
    return int(any(code != 0 for _, code in results))


if __name__ == '__main__':
    sys.exit(main())
