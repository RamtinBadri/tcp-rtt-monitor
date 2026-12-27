"""Run five clients simultaneously."""
from common import run_clients

if __name__ == '__main__':
    run_clients('concurrent', [4] * 5)
