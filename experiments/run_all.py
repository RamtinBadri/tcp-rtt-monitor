"""Run the seven experiments sequentially without overwriting earlier runs."""
import subprocess
import sys
from pathlib import Path


EXPERIMENTS = (
    '01_concurrent.py',
    '02_window.py',
    '03_delay.py',
    '04_drop.py',
    '05_late.py',
    '06_disconnect.py',
    '07_malformed.py',
)


def main():
    directory = Path(__file__).resolve().parent
    results = []
    for number, name in enumerate(EXPERIMENTS, 1):
        print(f'\n=== Experiment {number}/7: {name} ===', flush=True)
        result = subprocess.run([sys.executable, '-u', str(directory / name)], cwd=directory.parent)
        results.append((name, result.returncode))
        print(f'=== {name}: {"OK" if result.returncode == 0 else "FAILED"} ===', flush=True)

    print('\n=== Summary ===', flush=True)
    for name, code in results:
        print(f'{name}: {"OK" if code == 0 else f"FAILED (exit {code})"}', flush=True)
    return 1 if any(code != 0 for _, code in results) else 0


if __name__ == '__main__':
    sys.exit(main())
