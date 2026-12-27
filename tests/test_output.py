"""Run one test module and save its results without overwriting earlier runs."""
import csv
import os
import sys
import unittest
from pathlib import Path


class RecordingResult(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        self.outcomes[test.id()] = 'error'

    def addSuccess(self, test):
        super().addSuccess(test)
        self.outcomes[test.id()] = 'passed'

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.outcomes[test.id()] = 'failed'

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.outcomes[test.id()] = 'skipped'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.outcomes = {}


def run(module):
    parent = Path(__file__).resolve().parent / 'output'
    parent.mkdir(exist_ok=True)
    number = 1
    while True:
        output = parent / f'{Path(module.__file__).stem}-run-{number}'
        try:
            output.mkdir()
            break
        except FileExistsError:
            number += 1
    os.environ['RTT_TEST_OUTPUT'] = str(output)
    print(f'Output directory: {output}', flush=True)
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    with (output / 'test.log').open('w', encoding='utf-8') as log:
        result = unittest.TextTestRunner(stream=log, verbosity=2, resultclass=RecordingResult).run(suite)
    print((output / 'test.log').read_text(encoding='utf-8'), end='')
    with (output / 'test_results.csv').open('w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow(('test', 'result'))
        writer.writerows(result.outcomes.items())
    return 0 if result.wasSuccessful() else 1
