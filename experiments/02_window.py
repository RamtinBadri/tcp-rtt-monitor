"""Compare window sizes 1 and 10 under the same server settings."""
from common import run_clients

if __name__ == '__main__':
    run_clients('window', [1, 10])
