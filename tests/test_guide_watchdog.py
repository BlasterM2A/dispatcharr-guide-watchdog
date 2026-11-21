"""Guide Watchdog tests; no Django, Redis or Celery needed. Run: python3 -m unittest discover -s tests"""
import datetime
import importlib.util
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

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
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.state_path = pathlib.Path(tmp) / "state.json"
        self.enterContext(mock.patch.object(gw, "_context_data_dir", tmp))
        self.enterContext(mock.patch.object(gw, "LEGACY_DATA_DIR", pathlib.Path(tmp) / "missing"))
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
        gw._save_json(str(self.state_path), {"problems": {"coverage": "Guide coverage fell from 62% to 6%"}, "coverage_baseline": 62.1})
        self.check(76.0)
        self.assertEqual(self.sent, [])
        self.assertEqual(gw._load_json(self.state_path, {})["coverage_baseline"], 76.0)


class PluginStorage(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.legacy = self.root / "legacy"
        self.data_dir = self.root / "plugin-data"
        self.enterContext(mock.patch.object(gw, "LEGACY_DATA_DIR", self.legacy))
        self.enterContext(mock.patch.object(gw, "_context_data_dir", str(self.data_dir)))

    def test_run_uses_and_records_context_data_dir(self):
        gw._context_data_dir = str(self.root / "other")
        self.data_dir.mkdir()
        (self.data_dir / "state.json").write_text(
            '{"last": {"checked": "2026-11-21T12:00:00", "sources": [], "coverage_pct": 80, "covered": 8}}')
        result = gw.Plugin().run("report", {}, {"data_dir": str(self.data_dir)})
        self.assertIn("Checked 2026-11-21T12:00", result["message"])
        self.assertEqual(gw._data_dir(), str(self.data_dir))
        self.assertEqual(gw.Plugin.version, "1.2.2")
        self.assertNotIn("filesystem_write", gw.Plugin.capabilities)

    def test_scheduled_path_uses_plugin_manager(self):
        gw._context_data_dir = None
        loader = types.ModuleType("apps.plugins.loader")
        loader.PluginManager = mock.Mock()
        manager = loader.PluginManager.get.return_value
        manager.get_plugin.return_value = types.SimpleNamespace(data_dir=str(self.data_dir))
        with mock.patch.dict(sys.modules, {"apps.plugins.loader": loader}), \
             mock.patch.object(gw, "_settings_from_db", return_value=({}, True)):
            snapshot = {"checked": "2026-11-21T12:00:00+00:00", "sources": [],
                        "coverage_pct": 100, "covered": 1, "channels_with_epg": 1}
            with mock.patch.object(gw, "_collect", return_value=snapshot):
                self.assertIn("No problems", gw.scheduled_check())
        manager.get_plugin.assert_called_once_with(gw.PLUGIN_KEY)
        self.assertTrue((self.data_dir / "state.json").is_file())

    def test_fallback_uses_plugin_key_or_managed_slug(self):
        gw._context_data_dir = None
        loader = types.ModuleType("apps.plugins.loader")
        loader.PluginManager = mock.Mock()
        loader.PluginManager.get.side_effect = RuntimeError("registry unavailable")
        models = types.ModuleType("apps.plugins.models")
        models.PluginConfig = mock.Mock()
        first = models.PluginConfig.objects.filter.return_value.first
        first.side_effect = [None, types.SimpleNamespace(slug="guide-watchdog")]
        with mock.patch.dict(sys.modules, {"apps.plugins.loader": loader, "apps.plugins.models": models}), \
             mock.patch.object(gw, "__file__", str(self.root / gw.PLUGIN_KEY / "plugin.py")), \
             self.assertLogs(gw.LOGGER, level="WARNING") as logs:
            self.assertEqual(gw._data_dir(), str(self.root / "_data" / gw.PLUGIN_KEY))
            self.assertEqual(gw._data_dir(), str(self.root / "_data" / "guide-watchdog"))
        self.assertIn("Using fallback plugin storage", "\n".join(logs.output))

    def test_migration_copies_once_and_leaves_legacy_state(self):
        self.legacy.mkdir()
        legacy = self.legacy / "state.json"
        legacy.write_text('{"saved": true}')
        with self.assertLogs(gw.LOGGER, level="INFO") as logs:
            gw._data_dir()
        dest = self.data_dir / "state.json"
        self.assertEqual(dest.read_text(), '{"saved": true}')
        self.assertIn("state.json", logs.output[0])
        self.assertEqual(legacy.read_text(), '{"saved": true}')
        dest.unlink()
        gw._data_dir()
        self.assertFalse(dest.exists())

    def test_migration_skips_existing_state(self):
        self.legacy.mkdir()
        (self.legacy / "state.json").write_text('{"legacy": true}')
        self.data_dir.mkdir()
        dest = self.data_dir / "state.json"
        dest.write_text('{"current": true}')

        gw._data_dir()

        self.assertEqual(dest.read_text(), '{"current": true}')

    def test_missing_legacy_directory_is_ok(self):
        self.assertEqual(gw._data_dir(), str(self.data_dir))
        self.assertEqual([p for p in self.data_dir.iterdir() if p.name != ".migration.lock"], [])


if __name__ == "__main__":
    unittest.main()
