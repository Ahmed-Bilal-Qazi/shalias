import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))


class TestLoadConfig(unittest.TestCase):

    def test_missing_file_returns_blank(self):
        import tempfile, os
        with tempfile.TemporaryDirectory() as td:
            cfg_file = Path(td) / "config.json"
            with patch("shalias.config.CONFIG_FILE", cfg_file):
                from shalias.config import load_config
                cfg = load_config()
        self.assertEqual(cfg, {"aliases": {}, "groups": {}, "meta": {}})

    def test_sets_missing_defaults(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            cfg_file = Path(td) / "config.json"
            cfg_file.write_text(json.dumps({"aliases": {"x": {}}}))
            with patch("shalias.config.CONFIG_FILE", cfg_file):
                from shalias.config import load_config
                cfg = load_config()
        self.assertIn("groups", cfg)
        self.assertIn("meta", cfg)

    def test_save_and_reload(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            cfg_file    = Path(td) / "config.json"
            shalias_dir = Path(td)
            data = {"aliases": {"a": {"type": "run"}}, "groups": {}, "meta": {}}
            with patch("shalias.config.CONFIG_FILE", cfg_file), \
                 patch("shalias.config.SHALIAS_DIR",  shalias_dir):
                from shalias.config import save_config, load_config
                save_config(data)
                loaded = load_config()
        self.assertEqual(loaded["aliases"]["a"]["type"], "run")

    def test_no_tmp_files_left(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            cfg_file    = Path(td) / "config.json"
            shalias_dir = Path(td)
            with patch("shalias.config.CONFIG_FILE", cfg_file), \
                 patch("shalias.config.SHALIAS_DIR",  shalias_dir):
                from shalias.config import save_config
                save_config({"aliases": {}, "groups": {}, "meta": {}})
            leftovers = list(Path(td).glob("*.tmp"))
        self.assertEqual(leftovers, [])

    def test_backup_keeps_ten(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            cfg_file    = Path(td) / "config.json"
            backup_dir  = Path(td) / "backups"
            shalias_dir = Path(td)
            cfg_file.write_text("{}")
            with patch("shalias.config.CONFIG_FILE", cfg_file), \
                 patch("shalias.config.BACKUP_DIR",  backup_dir), \
                 patch("shalias.config.SHALIAS_DIR", shalias_dir):
                from shalias.config import backup_config
                for _ in range(15):
                    backup_config()
            backups = list(backup_dir.glob("config_*.json"))
        self.assertLessEqual(len(backups), 10)


class TestDamagedConfig(unittest.TestCase):
    """A bad config.json must never turn into an empty one that gets saved."""

    def setUp(self):
        import tempfile
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        self.cfg = self.td / "config.json"
        self.backups = self.td / "backups"
        self.backups.mkdir()
        self._p = [patch("shalias.config.CONFIG_FILE", self.cfg),
                   patch("shalias.config.BACKUP_DIR",  self.backups),
                   patch("sys.stdout")]
        for p in self._p:
            p.start()

    def tearDown(self):
        for p in self._p:
            p.stop()
        self._td.cleanup()

    def test_restores_newest_good_backup(self):
        from shalias.config import load_config
        good = {"aliases": {"keep": {"type": "run"}}, "groups": {}, "meta": {}}
        (self.backups / "config_20260101_000000.json").write_text(json.dumps(good))
        (self.backups / "config_20260102_000000.json").write_text("{broken")
        self.cfg.write_text("{also broken")
        cfg = load_config()
        self.assertIn("keep", cfg["aliases"])
        self.assertIn("keep", json.loads(self.cfg.read_text())["aliases"])
        self.assertEqual(len(list(self.td.glob("config.broken_*.json"))), 1)

    def test_stops_when_there_is_nothing_to_restore(self):
        from shalias.config import load_config
        self.cfg.write_text("{broken")
        with self.assertRaises(SystemExit):
            load_config()
        self.assertEqual(self.cfg.read_text(), "{broken")

    def test_drops_old_usage_counters(self):
        from shalias.config import load_config
        self.cfg.write_text(json.dumps({"aliases": {"a": {
            "type": "run", "use_count": 5, "last_used": "2026-01-01"}}}))
        entry = load_config()["aliases"]["a"]
        self.assertNotIn("use_count", entry)
        self.assertNotIn("last_used", entry)


if __name__ == "__main__":
    unittest.main()
