"""Edge-case probes for the switch endpoint, run as a unittest suite."""
import unittest

from capture.catalog import find_station_receipt
from tests.http_driver import DeskCase
from view.switch import find_switch


class SwitchEdgeTests(DeskCase):
    def open_t17(self):
        self.fire('T17')
        return self.apply()['comparison_id']

    def switch(self, old_id, *, code=200, request='S18', trigger='T18'):
        return self.request('POST', f'/comparisons/{old_id}/switch',
                            {'request_id': request, 'trigger': trigger}, code=code)

    def test_unknown_old_id_404(self):
        result = self.request('POST', '/comparisons/pair-99/switch',
                              {'request_id': 'S18', 'trigger': 'T18'}, code=404)
        self.assertEqual('unknown_comparison', result['status'])

    def test_invalid_inputs_400(self):
        old_id = self.open_t17()
        for body in ({'request_id': 'S18'}, {'request_id': 'S18', 'trigger': 'T18', 'x': 1},
                     {'request_id': 'bad id!', 'trigger': 'T18'}, {'request_id': 'S18', 'trigger': '***'},
                     {'request_id': 7, 'trigger': 'T18'}):
            with self.subTest(body=body):
                self.request('POST', f'/comparisons/{old_id}/switch', body, code=400)
        self.request('POST', '/comparisons/bad%20id/switch',
                     {'request_id': 'S18', 'trigger': 'T18'}, code=400)
        # No switch should have been registered by invalid applications.
        self.assertEqual('armed', self.switch(old_id)['status'])

    def test_first_capture_before_apply_400(self):
        old_id = self.open_t17()
        self.fire('T18')
        result = self.switch(old_id, code=400)
        self.assertEqual('invalid_input', result['status'])
        # A lost-reply capture also counts as an actual first capture.
        self.end(old_id)
        self.fire('T19')
        other = self.apply('T19', 'R19')['comparison_id']
        self.events.drop_next.add(('capture', 'north'))
        self.events.paused.add(('capture', 'south'))
        self.fire('T20', code=202)
        self.events.paused.clear()
        self.assertEqual('invalid_input', self.switch(other, request='S20', trigger='T20', code=400)['status'])

    def test_switch_on_ended_or_missing_old_409(self):
        old_id = self.open_t17()
        self.end(old_id)
        self.assertEqual('open_conflict', self.switch(old_id, code=409)['status'])

    def test_param_conflicts_409(self):
        old_id = self.open_t17()
        self.switch(old_id)
        self.switch(old_id, code=409, request='OTHER')
        self.switch(old_id, code=409, trigger='T19')
        # Same params still continue; unknown lesson request id is fine elsewhere.
        self.assertEqual('pending', self.switch(old_id, code=202)['status'])

    def test_request_id_reserved_against_normal_apply(self):
        old_id = self.open_t17()
        self.switch(old_id)
        # While the old comparison is open, any new normal application conflicts.
        result = self.apply('T19', 'S18', code=409)
        self.assertEqual('open_conflict', result['status'])

    def test_preparing_blocks_target_shots(self):
        old_id = self.open_t17()
        self.events.paused.add(('shot_status', 'south'))
        self.assertEqual('pending', self.switch(old_id, code=202)['status'])
        # Target trigger registers but does not capture while preparing.
        blocked = self.fire('T18', code=202)
        self.assertEqual('waiting', blocked['status'])
        self.assertIsNone(self.live.inspect(
            lambda desk: find_station_receipt(desk.stations['north'], 'L1', 'T18', '甲')))
        # Normal triggers still capture.
        self.assertEqual('ready', self.fire('T19')['status'])
        # Continuation completes preparation and may return armed.
        self.events.paused.clear()
        self.assertEqual('armed', self.switch(old_id)['status'])
        # Now the target captures.
        self.assertEqual('ready', self.fire('T18')['status'])
        done = self.switch(old_id)
        self.assertEqual('open', done['status'])
        self.assert_images(self.read(done['comparison_id']), self.fire('T18'),
                           [[15, 15, 22, 33], [41, 42, 43, 44]])

    def test_preparing_late_capture_400(self):
        old_id = self.open_t17()
        self.events.paused.add(('shot_status', 'south'))
        self.assertEqual('pending', self.switch(old_id, code=202)['status'])
        self.events.paused.clear()
        # Target trigger registers but stays uncaptured while preparing.
        self.fire('T18', code=202)
        # Inject an actual target capture directly at a station.
        def inject(desk):
            from capture.ring import capture_frame
            receipt = capture_frame(desk.stations['north'], 'L1', 'T18', '甲', 2, 2, bytes([15, 15, 22, 33]))
            self.assertIsNotNone(receipt)
        self.live.inspect(inject)
        self.assertEqual('invalid_input', self.switch(old_id, code=400)['status'])
        # The failed registration is removed; a fresh application 400s deterministically.
        self.assertEqual('invalid_input', self.switch(old_id, code=400)['status'])
        self.assertIsNone(self.live.inspect(lambda desk: find_switch(desk.db, 'L1')))

    def test_second_switch_per_lesson_409(self):
        old_id = self.open_t17()
        self.switch(old_id)
        self.fire('T18')
        new_id = self.switch(old_id)['comparison_id']
        # Competing via the new comparison id.
        self.assertEqual('request_conflict',
                         self.switch(new_id, request='S20', trigger='T20', code=409)['status'])
        # Re-claim still works after the new one is ended.
        self.end(new_id)
        replay = self.switch(old_id)
        self.assertEqual(new_id, replay['comparison_id'])

    def test_normal_apply_after_terminated_switch(self):
        old_id = self.open_t17()
        self.switch(old_id)
        self.end(old_id)
        self.switch(old_id, code=409)
        # The request id of a dead switch is free again for normal handling.
        self.fire('T18')
        opened = self.apply('T18', 'S18')
        self.assertEqual('open', opened['status'])
        self.assert_images(self.read(opened['comparison_id']), self.fire('T18'),
                           [[15, 15, 22, 33], [41, 42, 43, 44]])

    def test_switch_read_unavailable_503(self):
        old_id = self.open_t17()
        self.switch(old_id)
        self.fire('T18')
        new_id = self.switch(old_id)['comparison_id']
        self.assertEqual('open', self.read(new_id)['status'])

        def damage(desk):
            desk.db.execute("DELETE FROM switch_frames WHERE lesson = 'L1' AND mount = '乙'")
            desk.db.commit()
        self.live.inspect(damage)
        result = self.read(new_id, code=503)
        self.assertEqual('unavailable', result['status'])
        self.assertNotIn('images', result)

    def test_preparing_survives_restart(self):
        old_id = self.open_t17()
        self.events.paused.add(('shot_status', 'south'))
        self.assertEqual('pending', self.switch(old_id, code=202)['status'])
        self.live.restart()
        self.assertEqual('pending', self.switch(old_id, code=202)['status'])
        self.events.paused.clear()
        self.live.restart()
        self.assertEqual('armed', self.switch(old_id)['status'])
        self.fire('T18')
        done = self.switch(old_id)
        self.assertEqual('open', done['status'])
        self.assert_images(self.read(done['comparison_id']), self.fire('T18'),
                           [[15, 15, 22, 33], [41, 42, 43, 44]])


if __name__ == '__main__':
    unittest.main(verbosity=2)
