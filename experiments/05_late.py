"""Delay responses beyond the client's initial 1000 ms timeout."""
from common import run_clients

if __name__ == '__main__':
    run_clients('late', [10], low=1100, high=1100)
