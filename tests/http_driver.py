import json
import tempfile
import unittest
from contextlib import closing
from http.client import HTTPConnection
from threading import Thread

from lesson.http import initialize_desk, serve
from tests.fixtures import StationEvents, emit_scenario, load_samples


class RunningDesk:
    def __init__(self, root, exchange=None, chunk_size=4096):
        self.root = root
        self.exchange = exchange
        self.chunk_size = chunk_size
        self.server = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    def start(self):
        self.desk = initialize_desk(self.root, exchange=self.exchange, chunk_size=self.chunk_size)
        try:
            self.server = serve(self.desk, port=0)
        except BaseException:
            self.desk.close()
            raise
        self.worker = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.worker.start()

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.worker.join()
            self.server.server_close()
            self.desk.close()
            self.server = None

    def restart(self):
        self.stop()
        self.start()

    def call(self, method, path, payload=None):
        host, port = self.server.server_address
        with closing(HTTPConnection(host, port, timeout=5)) as client:
            data = None if payload is None else json.dumps(payload).encode('utf-8')
            client.request(method, path, data, {'Content-Type': 'application/json'})
            response = client.getresponse()
            return response.status, json.loads(response.read())

    def inspect(self, action):
        with self.desk.lock:
            return action(self.desk)


class DeskCase(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.events = StationEvents()
        self.live = self.enterContext(RunningDesk(root, self.events, chunk_size=2))
        self.samples = load_samples()
        self.start_lesson()

    def request(self, method, path, payload=None, *, code=200):
        actual_code, result = self.live.call(method, path, payload)
        self.assertEqual(code, actual_code, result)
        return result

    def start_lesson(self, lesson='L1', mounts=None, *, code=200):
        if mounts is None:
            mounts = {'甲': 'north', '乙': 'south'}
        return self.request('POST', '/lessons', {'lesson': lesson, 'mounts': mounts}, code=code)

    def fire(self, trigger, *, lesson='L1', samples=None, code=200):
        if samples is None:
            samples = self.samples[trigger]
        return self.request('POST', '/shots', {'lesson': lesson, 'trigger': trigger, 'samples': samples}, code=code)

    def proof(self, trigger='T17', *, lesson='L1'):
        return self.request('GET', f'/proof?lesson={lesson}&trigger={trigger}')

    def apply(self, trigger='T17', request_id='R17', *, lesson='L1', code=200):
        return self.request('POST', '/comparisons', {'lesson': lesson, 'trigger': trigger, 'request_id': request_id}, code=code)

    def read(self, comparison_id, *, code=200):
        return self.request('GET', f'/comparisons/{comparison_id}', code=code)

    def end(self, comparison_id):
        return self.request('POST', f'/comparisons/{comparison_id}/close', {})

    def handover(self, lesson='L1', *, code=200):
        return self.request('POST', f'/lessons/{lesson}/handover', {}, code=code)

    def assert_images(self, result, shot, expected_pixels):
        self.assertEqual('open', result['status'])
        self.assertEqual(['甲', '乙'], [image['mount'] for image in result['images']])
        self.assertEqual(shot['frames'], [{key: value for key, value in image.items() if key != 'gray'}
                                          for image in result['images']])
        self.assertEqual(expected_pixels, [image['gray'] for image in result['images']])

    def scenario(self, case_id, inputs, expected, actual, downstream_expected, downstream_actual, paths, oracle):
        self.assertEqual(expected, actual)
        self.assertEqual(downstream_expected, downstream_actual)
        emit_scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, paths, oracle)
