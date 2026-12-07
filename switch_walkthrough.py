import argparse
import unittest

from capture.catalog import find_station_receipt
from tests.http_driver import DeskCase


class ReviewFlow(DeskCase):
    def open_t17(self):
        shot = self.fire("T17")
        old_id = self.apply()["comparison_id"]
        self.assert_images(self.read(old_id), shot, [[0, 255, 255], [12, 12, 160]])
        return old_id, shot

    def first_t18(self):
        self.events.paused.add(("capture", "south"))
        self.events.drop_next.add(("capture", "north"))
        self.fire("T18", code=202)
        self.assertNotIn(("capture", "north"), self.events.drop_next)
        receipt = self.live.inspect(lambda desk: find_station_receipt(desk.stations["north"], "L1", "T18", "甲"))
        self.assertIsNotNone(receipt)
        return receipt.frame.public()

    def resume_south(self):
        self.events.paused.remove(("capture", "south"))


class FrozenControl(ReviewFlow):
    def test_ready_proof_cannot_replace_evicted_original(self):
        old_id, old_shot = self.open_t17()
        first = self.first_t18()
        self.resume_south()
        self.fire("T19")
        self.assertEqual(first, self.fire("T18")["frames"][0])
        self.fire("T20")
        self.assertEqual("ready", self.proof("T18")["status"])
        self.assert_images(self.read(old_id), old_shot, [[0, 255, 255], [12, 12, 160]])
        self.end(old_id)
        self.assertEqual("missing", self.apply("T18", "R18", code=410)["status"])


class SwitchWalkthrough(ReviewFlow):
    def switch(self, old_id, *, code=200, request="S18", trigger="T18"):
        return self.request("POST", f"/comparisons/{old_id}/switch",
                            {"request_id": request, "trigger": trigger}, code=code)

    def test_first_capture_survives_reopen_and_turnover(self):
        old_id, old_shot = self.open_t17()
        self.assertEqual("armed", self.switch(old_id)["status"])
        self.assertEqual("pending", self.switch(old_id, code=202)["status"])
        self.switch(old_id, code=409, request="Other")
        first = self.first_t18()
        self.live.restart()
        self.resume_south()
        self.fire("T19")
        self.assert_images(self.read(old_id), old_shot, [[0, 255, 255], [12, 12, 160]])
        target = self.fire("T18")
        self.assertEqual(first, target["frames"][0])
        self.fire("T20")
        first_reply = self.switch(old_id)
        self.live.restart()
        replay = self.switch(old_id)
        self.assertEqual(first_reply, replay)
        self.assertEqual("open", replay["status"])
        self.assertEqual("T18", replay["trigger"])
        self.assertEqual(target["frames"], replay["frames"])
        new_id = replay["comparison_id"]
        self.assertNotEqual(old_id, new_id)
        ended = self.read(old_id)
        self.assertEqual("ended", ended["status"])
        self.assertEqual(old_shot["frames"], ended["frames"])
        self.assertNotIn("images", ended)
        self.switch(old_id, code=409, trigger="T20")
        self.end(old_id)
        self.assert_images(self.read(new_id), target, [[15, 15, 22, 33], [41, 42, 43, 44]])
        self.handover(code=409)
        self.end(new_id)
        summary = self.handover()
        self.assertEqual({old_id, new_id}, {item["comparison_id"] for item in summary["comparisons"]
                                            if "comparison_id" in item})

    def test_closing_old_comparison_prevents_late_switch(self):
        old_id, _ = self.open_t17()
        self.assertEqual("armed", self.switch(old_id)["status"])
        self.first_t18()
        self.end(old_id)
        self.resume_south()
        self.fire("T18")
        self.switch(old_id, code=409)
        summary = self.handover()
        self.assertEqual("handed_over", summary["status"])
        self.assertEqual([old_id], [item["comparison_id"] for item in summary["comparisons"]
                                    if "comparison_id" in item])


def main():
    parser = argparse.ArgumentParser(description="双镜换看演练")
    parser.add_argument("--baseline", action="store_true", help="核对未加换看时的普通回看边界")
    args = parser.parse_args()
    case = FrozenControl if args.baseline else SwitchWalkthrough
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(case)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
