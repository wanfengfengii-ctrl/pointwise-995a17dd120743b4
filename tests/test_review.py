from capture.catalog import find_frame
from capture.chunks import ChunkUnavailable, read_frame_chunk
from capture.custody import get_preparation
from tests.http_driver import DeskCase
from view.receipts import find_open_comparison, find_request, list_lesson_comparisons


class ReviewTests(DeskCase):
    def test_view_survives_capture(self):
        original = self.fire('T17')
        issued = self.apply()
        comparison = issued['comparison_id']
        before = self.read(comparison)
        interleaved = []
        self.events.before('chunk', 'north', lambda: interleaved.append(self.live.desk.fire({
            'lesson': 'L1', 'trigger': 'T18', 'samples': self.samples['T18'],
        })), skip=1)
        self.assertEqual(before, self.read(comparison))
        later, = interleaved
        self.assertEqual(('T18', 'ready'), (later['trigger'], later['status']))
        self.assertEqual('ready', self.fire('T19')['status'])
        self.live.restart()
        after = self.read(comparison)
        self.assertEqual(before, after)
        self.assert_images(after, original, [[0, 255, 255], [12, 12, 160]])
        self.assertTrue(self.live.inspect(lambda desk: all(
            find_frame(desk.stations[frame['station']], frame['frame_id']).evicted for frame in later['frames']
        )))
        self.end(comparison)
        new_shot = self.fire('T20')
        new = self.apply('T20', 'R20')
        new_images = self.read(new['comparison_id'])
        self.assert_images(new_images, new_shot, [[7, 8], [9, 10]])
        self.scenario('v3', {'original': 'T17', 'later': ['T18', 'T19', 'T20']},
                      [[0, 255, 255], [12, 12, 160]], [item['gray'] for item in after['images']],
                      [[7, 8], [9, 10]], [item['gray'] for item in new_images['images']],
                      ['capture/custody.py', 'capture/ring.py', 'capture/chunks.py', 'view/read.py'],
                      '逐幅用独立固定像素和实拍原片号核对，后续原片也确实入槽和复用')

    def test_open_conflict(self):
        self.fire('T17')
        first = self.apply()
        self.fire('T18')
        conflict = self.apply('T18', 'R18', code=409)
        self.assertEqual('open_conflict', conflict['status'])
        self.assertNotIn('comparison_id', conflict)
        self.assertEqual(first, self.apply())
        self.end(first['comparison_id'])
        self.assertNotEqual(first['comparison_id'], self.apply('T18', 'R18')['comparison_id'])

    def test_restart_during_open(self):
        shot = self.fire('T17')
        self.events.paused.add(('prepare', 'south'))
        pending = self.apply(code=202)
        self.assertEqual('pending', pending['status'])
        self.assertNotIn('comparison_id', pending)
        states = self.live.inspect(lambda desk: self.preparation_states(desk, 'R17'))
        self.assertEqual(['prepared', None], states)
        self.assertIsNone(self.live.inspect(lambda desk: find_open_comparison(desk.db, 'L1')))
        self.live.restart()
        self.assertEqual(pending, self.apply(code=202))
        self.assertEqual('request_conflict', self.apply('T18', 'R17', code=409)['status'])
        self.events.paused.clear()
        issued = self.apply()
        self.assertEqual(issued, self.apply())
        all_requests = self.live.inspect(lambda desk: list_lesson_comparisons(desk.db, 'L1'))
        self.assertEqual(['open'], [item.status for item in all_requests])
        self.assert_images(self.read(issued['comparison_id']), shot, [[0, 255, 255], [12, 12, 160]])
        self.scenario('v4', {'held': '乙提交前', 'request_id': 'R17'}, ['prepared', None, 'pending'],
                      states + [pending['status']], ['open', 1], [issued['status'], len(all_requests)],
                      ['capture/custody.py', 'view/recovery.py', 'view/admission.py'],
                      '直接查各独立站库的实际准备记录，再验证公布件数量')

    def preparation_states(self, desk, request_id):
        current = find_request(desk.db, 'L1', request_id)
        facts = [get_preparation(desk.stations[station], current.request.attempt) for station in ('north', 'south')]
        return [fact.status if fact else None for fact in facts]

    def test_prepared_reply_lost(self):
        shot = self.fire('T17')
        self.events.drop_next.add(('prepare', 'south'))
        result = self.apply(code=202)
        self.assertNotIn('comparison_id', result)
        self.assertEqual(['prepared', 'prepared'], self.live.inspect(lambda desk: self.preparation_states(desk, 'R17')))
        self.live.restart()
        self.events.paused.add(('prepare', 'south'))
        first = self.apply()
        self.assertEqual(first, self.apply())
        self.assert_images(self.read(first['comparison_id']), shot, [[0, 255, 255], [12, 12, 160]])
        self.assertEqual(1, len(self.live.inspect(lambda desk: list_lesson_comparisons(desk.db, 'L1'))))

    def test_evicted_frame(self):
        original = self.fire('T17')
        proof = self.proof()
        frame_id = original['frames'][0]['frame_id']
        frame = self.live.inspect(lambda desk: find_frame(desk.stations['north'], frame_id).frame)
        first = self.live.inspect(lambda desk: read_frame_chunk(desk.stations['north'], frame, 0, 2))
        self.assertEqual(bytes((0, 255)), first.pixels)
        self.fire('T18')
        self.fire('T19')
        self.assertTrue(self.live.inspect(lambda desk: find_frame(desk.stations['north'], frame_id).evicted))
        with self.assertRaises(ChunkUnavailable) as failure:
            self.live.inspect(lambda desk: read_frame_chunk(desk.stations['north'], frame, 2, 1))
        self.assertEqual('missing', failure.exception.status)
        self.assertEqual(proof, self.proof())
        missing = self.apply(code=410)
        self.assertNotIn('comparison_id', missing)
        self.live.restart()
        self.assertEqual(missing, self.apply(code=410))
        newer = self.apply('T19', 'R19')
        self.scenario('v5', {'original': 'T17', 'spool_reuse': ['T18', 'T19']},
                      ['missing', False], [missing['status'], 'comparison_id' in missing],
                      ['open', 'T19'], [newer['status'], self.read(newer['comparison_id'])['trigger']],
                      ['capture/catalog.py', 'capture/chunks.py', 'view/admission.py'],
                      '同一物理槽已复用且原片覆盖有独立记录，缺片只能改选新触发')

    def test_request_identity(self):
        self.fire('T17')
        first = self.apply()
        self.fire('T19')
        self.live.restart()
        replayed = self.apply()
        self.assertEqual(first, replayed)
        conflict = self.apply('T19', 'R17', code=409)
        self.assertNotIn('comparison_id', conflict)
        current = self.read(first['comparison_id'])
        self.scenario('v6', {'request_id': 'R17', 'original': 'T17', 'changed': 'T19'},
                      [first['comparison_id'], 'request_conflict'], [replayed['comparison_id'], conflict['status']],
                      ['T17', [[0, 255, 255], [12, 12, 160]]],
                      [current['trigger'], [item['gray'] for item in current['images']]],
                      ['view/admission.py', 'view/receipts.py', 'view/read.py'],
                      '保留首次 HTTP 对照号用于核对，改参后原号仍指原始实拍')

    def test_pending_preparations_share_station_capacity(self):
        self.fire('T17')
        self.events.paused.add(('prepare', 'south'))
        self.apply(code=202)
        shot = self.fire('T18')
        other = self.apply('T18', 'R18', code=202)
        self.assertNotIn('comparison_id', other)
        self.assertEqual(['prepared', None], self.live.inspect(lambda desk: self.preparation_states(desk, 'R17')))
        self.assertEqual([None, None], self.live.inspect(lambda desk: self.preparation_states(desk, 'R18')))
        self.events.paused.clear()
        self.end(self.apply()['comparison_id'])
        new = self.apply('T18', 'R18')
        self.assert_images(self.read(new['comparison_id']), shot, [[15, 15, 22, 33], [41, 42, 43, 44]])
