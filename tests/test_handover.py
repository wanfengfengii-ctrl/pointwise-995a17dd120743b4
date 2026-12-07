from capture.custody import get_preparation, prepare_frame, protected_slots
from lesson.handover import find_handover
from tests.http_driver import DeskCase
from view.receipts import find_request, list_lesson_comparisons
from view.recovery import accept_preparation_reply


class HandoverTests(DeskCase):
    def test_close_with_late_reply(self):
        self.fire('T17')
        self.events.drop_next.add(('prepare', 'south'))
        self.apply(code=202)
        late, = self.events.replies[('prepare', 'south')]
        older = self.apply()['comparison_id']
        self.fire('T18')
        shot = self.fire('T19')
        self.end(older)
        new = self.apply('T19', 'R19')['comparison_id']
        self.assertIsNone(self.live.inspect(lambda desk: accept_preparation_reply(desk.db, desk.stations, self.events, late)))
        old_prepare = self.live.inspect(lambda desk: prepare_frame(desk.stations['south'], late.attempt, late.frame))
        self.assertEqual('released', old_prepare.status)
        self.fire('T20')
        after = self.read(older)
        self.assertEqual('ended', after['status'])
        self.assertNotIn('images', after)
        newer = self.read(new)
        self.assert_images(newer, shot, [[50, 60, 70], [80, 90, 100]])
        self.scenario('v7', {'old': 'T17', 'new': 'T19', 'late_station': 'south'},
                      ['ended', False], [after['status'], 'images' in after],
                      ['T19', [[50, 60, 70], [80, 90, 100]]],
                      [newer['trigger'], [item['gray'] for item in newer['images']]],
                      ['view/close.py', 'view/recovery.py', 'capture/custody.py', 'view/read.py'],
                      '重放实际扣留的准备回报，以旧号终态和新号的原始双幅核对')

    def test_release_once(self):
        self.fire('T17')
        old = self.apply()['comparison_id']
        request = self.live.inspect(lambda desk: find_request(desk.db, 'L1', 'R17').request)
        self.events.paused.add(('release', 'north'))
        ended = self.end(old)
        self.assertEqual('ended', ended['status'])
        self.assertEqual('ended', self.read(old)['status'])
        self.assertEqual('prepared', self.live.inspect(lambda desk: get_preparation(desk.stations['north'], request.attempt).status))
        self.live.restart()
        self.events.paused.clear()
        self.assertEqual(ended, self.end(old))
        self.assertEqual('released', self.live.inspect(lambda desk: get_preparation(desk.stations['north'], request.attempt).status))
        shot = self.fire('T20')
        new = self.apply('T20', 'R20')['comparison_id']
        self.assertEqual(ended, self.end(old))
        for station in ('north', 'south'):
            self.assertEqual(1, self.live.inspect(lambda desk: len(protected_slots(desk.stations[station]))))
        self.assert_images(self.read(new), shot, [[7, 8], [9, 10]])

    def test_open_blocks_handover(self):
        self.fire('T17')
        opened = self.apply()['comparison_id']
        self.fire('T18')
        self.fire('T19')
        self.assertEqual('unsettled', self.handover(code=409)['status'])
        self.assertIsNone(self.live.inspect(lambda desk: find_handover(desk.db, 'L1')))
        self.assertEqual('open', self.read(opened)['status'])
        self.end(opened)
        summary = self.handover()
        self.assertEqual(['T17', 'T18', 'T19'], [shot['trigger'] for shot in summary['observations']])
        self.assertEqual([('T17', 'ended')], [(item['trigger'], item['status']) for item in summary['comparisons']])

    def test_handover_isolation(self):
        original = self.fire('T17')
        issued = self.apply()
        blocked = self.handover(code=409)
        self.end(issued['comparison_id'])
        summary = self.handover()
        self.assertEqual([original], summary['observations'])
        self.assertEqual([issued | {'status': 'ended'}], summary['comparisons'])
        self.live.restart()
        self.assertEqual(summary, self.handover())
        self.assertEqual('ended', self.apply()['status'])
        self.assertEqual('lesson_closed', self.fire('T19', code=409)['status'])
        self.start_lesson('L2', {'甲': 'south', '乙': 'north'})
        new_shot = self.fire('T17', lesson='L2')
        self.assertEqual(1, new_shot['round'])
        self.assertEqual(['south', 'north'], [frame['station'] for frame in new_shot['frames']])
        self.assertTrue({frame['frame_id'] for frame in original['frames']}.isdisjoint(
            frame['frame_id'] for frame in new_shot['frames']))
        new = self.apply(lesson='L2')['comparison_id']
        self.assertNotEqual(issued['comparison_id'], new)
        self.assert_images(self.read(new), new_shot, [[0, 255, 255], [12, 12, 160]])
        self.scenario('v8', {'lessons': ['L1', 'L2'], 'trigger': 'T17', 'stations_rebound': True},
                      ['unsettled', 'handed_over'], [blocked['status'], summary['status']],
                      ['ended', 'L2', ['south', 'north']],
                      [self.read(issued['comparison_id'])['status'], self.read(new)['lesson'],
                       [frame['station'] for frame in new_shot['frames']]],
                      ['lesson/handover.py', 'lesson/session.py', 'trigger/requests.py', 'view/receipts.py'],
                      '交班前后对照实拍回执，重绑站点并用同名触发验证新旧归属')

    def test_handover_resolves_pending_custody_and_actual_receipts(self):
        self.fire('T17')
        self.events.paused.add(('prepare', 'south'))
        self.apply(code=202)
        self.events.drop_next.add(('capture', 'south'))
        self.fire('T18', code=202)
        self.events.paused.add(('release', 'north'))
        self.assertEqual('unsettled', self.handover(code=409)['status'])
        self.assertIsNone(self.live.inspect(lambda desk: find_handover(desk.db, 'L1')))
        self.live.restart()
        self.events.paused.remove(('release', 'north'))
        summary = self.handover()
        self.assertEqual(['ready', 'ready'], [observation['status'] for observation in summary['observations']])
        self.assertEqual('ended', summary['comparisons'][0]['status'])
        self.assertNotIn('comparison_id', summary['comparisons'][0])
        self.assertEqual(set(), self.live.inspect(lambda desk: protected_slots(desk.stations['north'])))

    def test_initialization_preserves(self):
        shot = self.fire('T17')
        proof = self.proof()
        issued = self.apply()
        images = self.read(issued['comparison_id'])

        def change_configuration(desk):
            north = desk.stations['north']
            with north:
                north.execute("UPDATE station_config SET display_name = ? WHERE station_id = 'north'", ('讲解台甲改名',))
                removed = north.execute('DELETE FROM slots WHERE slot = 1 AND sequence IS NULL')
                self.assertEqual(1, removed.rowcount)

        self.live.inspect(change_configuration)
        self.live.restart()
        self.live.restart()

        def inspect_configuration(desk):
            north = desk.stations['north']
            name = north.execute("SELECT display_name FROM station_config WHERE station_id = 'north'").fetchone()[0]
            slots = [(row['slot'], row['sequence']) for row in north.execute('SELECT slot, sequence FROM slots ORDER BY slot')]
            frame_count = north.execute('SELECT COUNT(*) FROM frames').fetchone()[0]
            return name, slots, frame_count, len(list_lesson_comparisons(desk.db, 'L1'))

        self.assertEqual(('讲解台甲改名', [(0, 1), (1, None)], 1, 1), self.live.inspect(inspect_configuration))
        self.assertEqual(shot, self.fire('T17'))
        self.assertEqual(proof, self.proof())
        self.assertEqual(issued, self.apply())
        self.assertEqual(images, self.read(issued['comparison_id']))
