"""Measure with response delays uniformly distributed from 10 to 200 ms."""
from common import run_clients

if __name__ == '__main__':
    run_clients('delay', [10], low=10, high=200)
