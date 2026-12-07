from capture.catalog import find_station_receipt
from tests.http_driver import DeskCase


class ObserveTests(DeskCase):
    def test_gray_proof(self):
        shot = self.fire('T17')
        proof = self.proof()
        self.assertEqual('ready', proof['status'])
        first, second = proof['frames']
        expected_first = [1] + [0] * 254 + [2]
        expected_second = [0] * 256
        expected_second[12], expected_second[160] = 2, 1
        self.assertEqual(expected_first, first['counts'])
        self.assertEqual(expected_second, second['counts'])
        self.assertEqual((12, 160), (second['minimum'], second['maximum']))
        self.assertEqual([item['frame_id'] for item in shot['frames']], [item['frame_id'] for item in proof['frames']])
        comparison = self.apply()
        images = self.read(comparison['comparison_id'])
        self.assert_images(images, shot, [[0, 255, 255], [12, 12, 160]])
        self.scenario('v1', {'trigger': 'T17', 'samples': self.samples['T17']},
                      [1, 2, 3, 0, 255], [first['counts'][0], first['counts'][255], sum(first['counts']),
                                             first['minimum'], first['maximum']],
                      [[0, 255, 255], [12, 12, 160]], [image['gray'] for image in images['images']],
                      ['capture/ring.py', 'proof/histogram.py', 'proof/pair.py', 'view/read.py'],
                      '手数三像素和各灰度重数，再对照公开读图顺序和输入字节')

    def test_reversed_receipts(self):
        self.events.paused.add(('capture', 'north'))
        only_second = self.fire('T17', code=202)
        self.assertEqual(['甲'], only_second['missing_mounts'])
        self.assertEqual('乙', only_second['frames'][0]['mount'])
        self.assertEqual('south', only_second['frames'][0]['station'])
        self.events.paused.clear()
        ready = self.fire('T17')
        from_stations = self.live.inspect(lambda desk: [
            find_station_receipt(desk.stations[station], 'L1', 'T17', mount).frame.frame_id
            for station, mount in (('north', '甲'), ('south', '乙'))
        ])
        proof = self.proof()
        self.assertEqual(from_stations, [frame['frame_id'] for frame in ready['frames']])
        self.assertEqual(from_stations, [frame['frame_id'] for frame in proof['frames']])
        self.assertEqual(['甲', '乙'], [frame['mount'] for frame in proof['frames']])
        self.assertEqual([0, 12], [frame['minimum'] for frame in proof['frames']])

    def test_invalid_frame(self):
        invalid = [
            {'width': 0, 'height': 1, 'gray': []},
            {'width': 1, 'height': -1, 'gray': []},
            {'width': 1, 'height': 1, 'gray': []},
            {'width': 2, 'height': 1, 'gray': [7]},
            {'width': 1, 'height': 1, 'gray': [256]},
            {'width': 1, 'height': 1, 'gray': [-1]},
            {'width': 1, 'height': 1, 'gray': [True]},
            {'width': 1.5, 'height': 1, 'gray': [20]},
        ]
        for bad in invalid:
            with self.subTest(bad=bad):
                response = self.fire('T17', samples=self.samples['T17'] | {'乙': bad}, code=400)
                self.assertEqual('invalid_frame', response['status'])
        self.assertEqual('unknown_shot', self.request('GET', '/proof?lesson=L1&trigger=T17', code=404)['status'])
        self.assertIsNone(self.live.inspect(lambda desk: find_station_receipt(desk.stations['north'], 'L1', 'T17', '甲')))
        self.assertEqual(1, self.fire('T17')['round'])

    def test_fire_replay(self):
        original = self.fire('T17')
        same_pixels = self.fire('T18', samples=self.samples['T17'])
        self.assertEqual(2, same_pixels['round'])
        self.assertNotEqual([item['frame_id'] for item in original['frames']],
                            [item['frame_id'] for item in same_pixels['frames']])
        self.assertEqual(3, self.fire('T19')['round'])
        self.live.restart()
        self.assertEqual(original, self.fire('T17'))
        self.assertEqual('shot_conflict', self.fire('T17', samples=self.samples['T18'], code=409)['status'])
        self.assertEqual(4, self.fire('T20')['round'])

    def test_capture_reply_lost(self):
        self.events.drop_next.add(('capture', 'south'))
        partial = self.fire('T17', code=202)
        lost, = self.events.replies[('capture', 'south')]
        self.assertEqual(['乙'], partial['missing_mounts'])
        self.live.restart()
        self.events.paused.add(('capture', 'south'))
        ready = self.fire('T17')
        self.assertEqual(1, ready['round'])
        self.assertEqual(lost.frame.frame_id, ready['frames'][1]['frame_id'])

    def test_partial_capture(self):
        self.events.paused.add(('capture', 'south'))
        progress = self.fire('T17', code=202)
        proof = self.proof()
        self.assertEqual('partial', proof['status'])
        self.assertEqual(['乙'], proof['missing_mounts'])
        first, = proof['frames']
        self.assertEqual('甲', first['mount'])
        self.assertEqual(progress['frames'][0]['frame_id'], first['frame_id'])
        self.assertEqual([1] + [0] * 254 + [2], first['counts'])
        pending = self.apply(code=202)
        self.assertEqual('pending', pending['status'])
        self.assertNotIn('comparison_id', pending)
        self.events.paused.clear()
        self.fire('T17')
        paired = self.proof()
        self.assertEqual(first, paired['frames'][0])
        self.scenario('v2', {'trigger': 'T17', 'held_mount': '乙'},
                      {'present': ['甲'], 'missing': ['乙']},
                      {'present': [item['mount'] for item in proof['frames']], 'missing': proof['missing_mounts']},
                      ['ready', 'open'], [paired['status'], self.apply()['status']],
                      ['trigger/receipts.py', 'proof/pair.py', 'view/admission.py'],
                      '扣留乙提交时仅甲有实绩，补乙后才能发整对')

    def test_mounts_are_fixed_and_exclusive(self):
        self.assertEqual('mount_conflict', self.start_lesson('L2', code=409)['status'])
        self.assertEqual('invalid_mounts', self.start_lesson('bad', {'甲': 'north', '乙': 'north'}, code=400)['status'])
        self.assertEqual('invalid_mounts', self.start_lesson('bad', {'甲': 'north'}, code=400)['status'])
        self.assertEqual('active', self.start_lesson()['status'])
        self.assertEqual('lesson_conflict', self.start_lesson('L1', {'甲': 'south', '乙': 'north'}, code=409)['status'])
