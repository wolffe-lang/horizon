import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location("idle", Path(__file__).with_name("idle.py"))
idle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(idle)


def rss(kib=8192):
    return [[second, kib] for second in range(600)]


def buckets(clock=True):
    return [dict(minute=i, timer=int(clock), other=0, protocol=4, external=0,
                 clock_commits=int(clock), other_commits=0) for i in range(10)]


class IdleBudget(unittest.TestCase):
    def test_reports_rss_range_and_keeps_heartbeats_out_of_self_wakes(self):
        samples = rss()
        samples[-1][1] = 16 * 1024
        a = idle.assess(True, samples, buckets())
        self.assertEqual(a["status"], "pass")
        self.assertEqual(a["rss_kib"], {"min": 8192, "max": 16384})
        self.assertEqual(a["self_wakes"], [1] * 10)
        self.assertEqual(a["protocol_wakes"], [4] * 10)

    def test_one_rss_spike_fails_even_with_low_average(self):
        samples = rss()
        samples[399][1] = 16385
        self.assertEqual(idle.assess(True, samples, buckets())["status"], "fail")

    def test_idle_wakes_are_counted_per_minute_not_averaged(self):
        minute = buckets()
        minute[4]["other"] = 2
        self.assertEqual(idle.assess(True, rss(), minute)["status"], "fail")
        minute[4]["other"] = 1
        self.assertEqual(idle.assess(True, rss(), minute)["status"], "pass")

    def test_clock_disabled_requires_zero_self_wakes_and_commits(self):
        minute = buckets(False)
        self.assertEqual(idle.assess(False, rss(), minute)["status"], "pass")
        minute[5]["timer"] = 1
        self.assertEqual(idle.assess(False, rss(), minute)["status"], "fail")
        minute[5]["timer"] = 0
        minute[6]["clock_commits"] = 1
        self.assertEqual(idle.assess(False, rss(), minute)["status"], "fail")

    def test_more_than_one_clock_paint_or_any_nonclock_commit_fails(self):
        minute = buckets()
        minute[7]["clock_commits"] = 2
        self.assertEqual(idle.assess(True, rss(), minute)["status"], "fail")
        minute[7]["clock_commits"] = 1
        minute[9]["other_commits"] = 1
        self.assertEqual(idle.assess(True, rss(), minute)["status"], "fail")

    def test_holes_duplicate_minutes_perturbation_and_invalid_counts_are_not_evidence(self):
        self.assertEqual(idle.assess(True, rss()[:-1], buckets())["status"], "not_measured")
        samples = rss()
        samples[210][0] -= 1
        self.assertEqual(idle.assess(True, samples, buckets())["status"], "not_measured")
        minute = buckets()
        minute[8]["minute"] = 7
        self.assertEqual(idle.assess(True, rss(), minute)["status"], "not_measured")
        minute = buckets()
        minute[0]["external"] = 1
        self.assertEqual(idle.assess(True, rss(), minute)["status"], "not_measured")
        minute[0]["external"] = 0
        minute[7]["protocol"] = -1
        self.assertEqual(idle.assess(True, rss(), minute)["status"], "not_measured")


if __name__ == "__main__":
    unittest.main(verbosity=2)
