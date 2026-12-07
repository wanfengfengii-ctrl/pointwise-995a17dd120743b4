import json
from pathlib import Path

from trigger.delivery import StationExchange


def load_samples():
    path = Path(__file__).resolve().parents[1] / 'samples' / 'frames.json'
    return json.loads(path.read_text(encoding='utf-8'))


class StationEvents(StationExchange):
    def __init__(self):
        self.paused = set()
        self.drop_next = set()
        self.replies = {}
        self.before_calls = {}

    def before(self, operation, station, callback, *, skip=0):
        self.before_calls[(operation, station)] = (skip, callback)

    def call(self, operation, station, action):
        key = (operation, station)
        if key in self.paused:
            return None
        if key in self.before_calls:
            skip, callback = self.before_calls[key]
            if skip:
                self.before_calls[key] = (skip - 1, callback)
            else:
                del self.before_calls[key]
                callback()
        result = super().call(operation, station, action)
        if key in self.drop_next and result is not None:
            self.drop_next.remove(key)
            self.replies.setdefault(key, []).append(result)
            return None
        return result


def emit_scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, paths, oracle):
    record = {'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
              'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
              'code_paths': paths, 'oracle': oracle}
    print('POINTWISE_SCENARIO ' + json.dumps(record, ensure_ascii=False, sort_keys=True), flush=True)
