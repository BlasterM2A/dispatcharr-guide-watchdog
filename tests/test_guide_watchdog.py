"""Guide Watchdog tests; no Django, Redis or Celery needed. Run: python3 -m unittest discover -s tests"""
import datetime
import importlib.util
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
celery = types.ModuleType("celery")
celery.shared_task = lambda *a, **k: (lambda f: f)
sys.modules.setdefault("celery", celery)
spec = importlib.util.spec_from_file_location("_t_guide_watchdog", ROOT / "guide_watchdog" / "plugin.py")
gw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gw)


class GuideWatchdogProblems(unittest.TestCase):
    now = "2026-11-03T10:00:00+00:00"
    settings = {"stale_hours": 36, "horizon_hours": 12, "coverage_drop_points": 15, "coverage_hours": 6}

    def src(self, **kw):
        s = {"id": 1, "name": "EPGenius", "type": "xmltv", "active": True, "status": "success", "message": "",
             "updated": "2026-11-03T08:00:00+00:00", "hours_left": 40.0, "visible_channels_assigned": 900, "ignored": False}
        s.update(kw)
        return s

    def snap(self, sources, cov=60.0):
        return {"checked": self.now, "sources": sources, "coverage_pct": cov}

    def test_healthy(self):
        self.assertEqual(gw._problems(self.snap([self.src()]), self.settings, 60.0), {})

    def test_error_source(self):
        p = gw._problems(self.snap([self.src(status="error", message="HTTP 403")]), self.settings, None)
        self.assertIn("403", p["src1"])

    def test_disabled_source_still_used(self):
        p = gw._problems(self.snap([self.src(active=False, status="disabled", visible_channels_assigned=12)]), self.settings, None)
        self.assertIn("12 visible channels", p["src1"])

    def test_disabled_unused_source_is_quiet(self):
        p = gw._problems(self.snap([self.src(active=False, status="disabled", visible_channels_assigned=0)]), self.settings, None)
        self.assertEqual(p, {})

    def test_stale_and_running_dry(self):
        p = gw._problems(self.snap([self.src(updated="2026-11-01T08:00:00+00:00")]), self.settings, None)
        self.assertIn("no refresh for 50 h", p["src1"])
        p = gw._problems(self.snap([self.src(hours_left=5.0)]), self.settings, None)
        self.assertIn("run out in 5.0 h", p["src1"])

    def test_ignored_source(self):
        p = gw._problems(self.snap([self.src(status="error", ignored=True)]), self.settings, None)
        self.assertEqual(p, {})

    def test_coverage_drop(self):
        p = gw._problems(self.snap([self.src()], cov=40.0), self.settings, 60.0)
        self.assertIn("60.0% to 40.0%", p["coverage"])
        self.assertNotIn("coverage", gw._problems(self.snap([self.src()], cov=50.0), self.settings, 60.0))


class GuideWatchdogDebounce(unittest.TestCase):
    def setUp(self):
        import tempfile
        gw.STATE = tempfile.mkdtemp() + "/state.json"
        self.sent = []
        gw._notify = lambda settings, subject, text: self.sent.append(subject) or []
        gw._system_event = lambda *a, **k: None

    def check(self, cov):
        src = {"id": 1, "name": "S", "type": "xmltv", "active": True, "status": "success", "message": "",
               "updated": "2026-11-03T08:00:00+00:00", "hours_left": 100.0, "visible_channels_assigned": 900, "ignored": False}
        gw._collect = lambda s: {"checked": "2026-11-03T10:00:00+00:00", "sources": [src], "visible_channels": 1000,
                                 "channels_with_epg": 900, "covered": int(9 * cov), "coverage_pct": cov}
        return gw._do_check({"coverage_drop_points": 15}, "test")

    def test_one_dip_is_quiet_two_alert(self):
        self.check(80.0)
        self.check(20.0)
        self.assertEqual(self.sent, [])
        self.check(80.0)
        self.assertEqual(self.sent, [])
        self.check(20.0)
        self.check(20.0)
        self.assertEqual(len(self.sent), 1)
        self.check(80.0)
        self.assertEqual(len(self.sent), 2)  # cleared

    def test_old_basis_coverage_problem_dropped_quietly(self):
        gw._save_json(gw.STATE, {"problems": {"coverage": "Guide coverage fell from 62% to 6%"}, "coverage_baseline": 62.1})
        self.check(76.0)
        self.assertEqual(self.sent, [])
        self.assertEqual(gw._load_json(gw.STATE, {})["coverage_baseline"], 76.0)


if __name__ == "__main__":
    unittest.main()
