"""Measure with 30% simulated response drops."""
from common import run_clients

if __name__ == '__main__':
    run_clients('drop', [10], drop=0.3)
