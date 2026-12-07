import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import RLock
from urllib.parse import parse_qs, urlsplit

from capture.catalog import initialize_station
from capture.custody import initialize_custody
from capture.ring import SLOTS_PER_STATION
from lesson.handover import initialize_handovers, submit_handover
from lesson.rounds import initialize_rounds
from lesson.session import BusinessError, get_lesson, identifier, initialize_lessons, start_lesson
from proof.history import initialize_proofs
from proof.pair import get_pair_proof
from trigger.delivery import StationExchange, dispatch_shot, reconcile_station_receipts
from trigger.receipts import initialize_shot_receipts
from trigger.requests import find_shot, initialize_shot_requests, register_shot
from trigger.status import get_shot_status
from view.admission import request_comparison
from view.close import close_comparison
from view.read import read_comparison
from view.receipts import initialize_comparisons
from view.switch import find_active_switch, initialize_switches, request_switch, secure_switch_frames

STATIONS = {'north': '北镜站', 'south': '南镜站'}


def _expect_keys(body, *keys):
    if set(body) != set(keys):
        raise BusinessError(400, 'invalid_input', '请求字段不符合接口约定')


class Desk:
    def __init__(self, db, stations, exchange, chunk_size):
        self.db = db
        self.stations = stations
        self.exchange = exchange
        self.chunk_size = chunk_size
        self.lock = RLock()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        with self.lock:
            for connection in (*self.stations.values(), self.db):
                connection.close()

    def lesson(self, value):
        lesson = get_lesson(self.db, identifier(value))
        if lesson is None:
            raise BusinessError(404, 'unknown_lesson', '未知课程')
        return lesson

    def fire(self, body):
        _expect_keys(body, 'lesson', 'trigger', 'samples')
        lesson = self.lesson(body['lesson'])
        shot = register_shot(self.db, lesson, body['trigger'], body['samples'])
        if lesson.status == 'active':
            switch = find_active_switch(self.db, lesson.lesson)
            if switch is not None and switch.status == 'preparing' and shot.trigger == switch.trigger:
                # 换看准备未齐：目标触发只登记，两镜均不产生首拍。
                return get_shot_status(self.db, shot.lesson, shot.trigger).public()
            if switch is not None:
                secure_switch_frames(self.db, self.stations, lesson, switch)
            dispatch_shot(self.db, self.stations, self.exchange, lesson, shot)
            if switch is not None:
                secure_switch_frames(self.db, self.stations, lesson, switch)
        return get_shot_status(self.db, shot.lesson, shot.trigger).public()

    def proof(self, query):
        _expect_keys(query, 'lesson', 'trigger')
        if any(len(values) != 1 for values in query.values()):
            raise BusinessError(400, 'invalid_input', '每个查询字段须出现一次')
        lesson = self.lesson(query['lesson'][0])
        trigger = identifier(query['trigger'][0])
        self.reconcile_shot(lesson, trigger)
        result = get_pair_proof(self.db, lesson.lesson, trigger)
        if result is None:
            raise BusinessError(404, 'unknown_shot', '未登记该触发')
        return result.public()

    def reconcile_shot(self, lesson, trigger):
        if lesson.status == 'active':
            shot = find_shot(self.db, lesson.lesson, trigger)
            if shot is not None:
                reconcile_station_receipts(self.db, self.stations, lesson, shot)

    def route(self, method, path, query, body):
        segments = path.split('/')
        if method == 'GET':
            if path == '/proof':
                return 200, self.proof(parse_qs(query, keep_blank_values=True))
            if segments[:2] == ['', 'comparisons'] and len(segments) == 3:
                result = read_comparison(self.db, self.stations, self.exchange, identifier(segments[2]), self.chunk_size)
                return 200, result.public()
        elif method == 'POST':
            if path == '/lessons':
                _expect_keys(body, 'lesson', 'mounts')
                return 200, start_lesson(self.db, body['lesson'], body['mounts'], self.stations).public()
            if path == '/shots':
                result = self.fire(body)
                return (200 if result['status'] == 'ready' else 202), result
            if path == '/comparisons':
                _expect_keys(body, 'lesson', 'trigger', 'request_id')
                lesson = self.lesson(body['lesson'])
                trigger = identifier(body['trigger'])
                self.reconcile_shot(lesson, trigger)
                result = request_comparison(self.db, self.stations, self.exchange, lesson, trigger, body['request_id'])
                return {'pending': 202, 'missing': 410}.get(result.status, 200), result.public()
            if len(segments) == 4 and segments[:2] == ['', 'comparisons'] and segments[3] == 'switch':
                _expect_keys(body, 'request_id', 'trigger')
                result = request_switch(self.db, self.stations, self.exchange,
                                        identifier(segments[2]), body['request_id'], body['trigger'])
                return (202 if result['status'] == 'pending' else 200), result
            if len(segments) == 4 and segments[:2] == ['', 'comparisons'] and segments[3] == 'close':
                _expect_keys(body)
                result = close_comparison(self.db, self.stations, self.exchange, identifier(segments[2]))
                return 200, result.public()
            if len(segments) == 4 and segments[:2] == ['', 'lessons'] and segments[3] == 'handover':
                _expect_keys(body)
                return 200, submit_handover(self.db, self.stations, self.exchange, self.lesson(segments[2])).public()
        raise BusinessError(404, 'unknown_route', '未知接口')


def initialize_desk(root, exchange=None, chunk_size=4096):
    if type(chunk_size) is not int or chunk_size <= 0:
        raise ValueError('分块大小须为正整数')
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    connections = []

    def connect(path):
        connection = sqlite3.connect(path, check_same_thread=False)
        connections.append(connection)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
        return connection

    try:
        db = connect(root / 'desk.sqlite3')
        for initialize in (initialize_lessons, initialize_rounds, initialize_shot_requests,
                           initialize_shot_receipts, initialize_proofs, initialize_comparisons, initialize_handovers,
                           initialize_switches):
            initialize(db)
        stations = {}
        for station, name in STATIONS.items():
            connection = connect(root / f'{station}.sqlite3')
            initialize_station(connection, station, name, SLOTS_PER_STATION)
            initialize_custody(connection)
            stations[station] = connection
        return Desk(db, stations, exchange if exchange is not None else StationExchange(), chunk_size)
    except BaseException:
        for connection in connections:
            connection.close()
        raise


class DeskHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._handle_request('GET')

    def do_POST(self):
        self._handle_request('POST')

    def _read_json(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length < 0 or self.headers.get('Transfer-Encoding') is not None:
                raise ValueError('无效的请求体长度')
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError('请求体长度不符')
            body = json.loads(raw.decode('utf-8'))
            if not isinstance(body, dict):
                raise ValueError('请求体须为 JSON 对象')
            return body
        except ValueError as exc:
            raise BusinessError(400, 'invalid_input', '无法读取 JSON 请求体') from exc

    def _handle_request(self, method):
        try:
            target = urlsplit(self.path)
        except ValueError:
            self._write_json(400, {'status': 'invalid_input', 'detail': '请求路径无效'})
            return
        try:
            body = self._read_json() if method == 'POST' else {}
            desk = self.server.desk
            with desk.lock:
                code, result = desk.route(method, target.path, target.query, body)
        except BusinessError as exc:
            code, result = exc.http_status, {'status': exc.status, 'detail': str(exc)}
        self._write_json(code, result)

    def _write_json(self, code, result):
        data = json.dumps(result, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        # Callers receive HTTP status and structured results.
        return


class DeskServer(HTTPServer):
    def __init__(self, address, desk):
        self.desk = desk
        super().__init__(address, DeskHandler)


def serve(desk, host='127.0.0.1', port=8000):
    return DeskServer((host, port), desk)


def main():
    parser = argparse.ArgumentParser(description='自然馆双镜观察台')
    parser.add_argument('--data', required=True)
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--init-only', action='store_true')
    args = parser.parse_args()
    with initialize_desk(args.data) as desk:
        if not args.init_only:
            with serve(desk, port=args.port) as server:
                print(f'http://127.0.0.1:{server.server_port}', flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    return


if __name__ == '__main__':
    main()
