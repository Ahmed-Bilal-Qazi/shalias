import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))


def _capture(fn, *a, **kw):
    """Run *fn* and hand back whatever it printed."""
    buf = io.StringIO()
    with patch("sys.stdout", buf):
        fn(*a, **kw)
    return buf.getvalue()


# ── PATH diagnostics ──────────────────────────────────────────────────────────

class TestPathChecks(unittest.TestCase):

    def setUp(self):
        from shalias import path_manager
        self.pm  = path_manager
        self.bin = Path.home() / ".shalias" / "bin"

    def _with_path(self, value):
        return patch.dict(os.environ, {"PATH": value})

    def test_active_when_on_the_path(self):
        with self._with_path(os.pathsep.join(["/usr/bin", str(self.bin)])):
            self.assertTrue(self.pm.path_is_active())

    def test_not_active_when_absent(self):
        with self._with_path("/usr/bin"):
            self.assertFalse(self.pm.path_is_active())

    def test_trailing_separator_still_counts(self):
        with self._with_path(str(self.bin) + os.sep):
            self.assertTrue(self.pm.path_is_active())

    def test_a_similar_looking_directory_does_not_count(self):
        with self._with_path(str(self.bin) + "2"):
            self.assertFalse(self.pm.path_is_active())


class TestDoctorPathAdvice(unittest.TestCase):

    def test_says_nothing_when_the_path_is_fine(self):
        from shalias import path_manager as run_ops
        with patch("shalias.path_manager.path_is_active", return_value=True):
            self.assertEqual(_capture(run_ops.check_path), "")

    def test_adds_the_path_entry_when_it_was_never_set(self):
        from shalias import path_manager as run_ops
        with patch("shalias.path_manager.path_is_active",    return_value=False), \
             patch("shalias.path_manager.path_is_persisted", return_value=False), \
             patch("shalias.path_manager.add_to_path") as add:
            out = _capture(run_ops.check_path)
        add.assert_called_once()
        self.assertIn("new terminal", out)

    def test_hands_you_the_one_liner_when_the_shell_is_just_stale(self):
        from shalias import path_manager as run_ops
        from shalias.path_manager import activate_hint
        with patch("shalias.path_manager.path_is_active",    return_value=False), \
             patch("shalias.path_manager.path_is_persisted", return_value=True), \
             patch("shalias.path_manager.add_to_path") as add:
            out = _capture(run_ops.check_path)
        add.assert_not_called()
        for line in activate_hint().splitlines():
            self.assertIn(line, out)
        self.assertNotIn("shalias install", out)



class TestInstallPutsBinOnPath(unittest.TestCase):

    def test_pip_install_still_adds_the_alias_folder(self):
        # A pip install puts `shalias` on PATH, but not ~/.shalias/bin where
        # the aliases live - that was why fresh machines couldn't run any.
        import tempfile
        from shalias.commands import install
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            with patch.object(install, "SHALIAS_DIR", td), \
                 patch.object(install, "BIN_DIR",     td / "bin"), \
                 patch.object(install, "BACKUP_DIR",  td / "backups"), \
                 patch.object(install, "CONFIG_FILE", td / "config.json"), \
                 patch("shalias.config.SHALIAS_DIR",  td), \
                 patch("shalias.config.CONFIG_FILE",  td / "config.json"), \
                 patch.object(install, "add_to_path") as add, \
                 patch.object(sys, "argv", [str(td / "shalias.exe")]):
                _capture(install.cmd_install, None)
        add.assert_called_once()


class TestUnixRcFiles(unittest.TestCase):

    def _add(self, shell, make=()):
        import tempfile
        from shalias import path_manager
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        home = Path(td.name)
        for rc in make:
            (home / rc).parent.mkdir(parents=True, exist_ok=True)
            (home / rc).write_text("")
        with patch.object(path_manager, "HOME", home), \
             patch.object(path_manager, "BIN_DIR", home / ".shalias" / "bin"), \
             patch.dict(os.environ, {"SHELL": shell}):
            _capture(path_manager._unix_add)
        return home

    def test_zsh_gets_a_zshrc_even_if_there_was_none(self):
        home = self._add("/bin/zsh")
        self.assertIn(".shalias", (home / ".zshrc").read_text())

    def test_fish_gets_fish_syntax(self):
        home = self._add("/usr/bin/fish", make=[".config/fish/config.fish"])
        fish = (home / ".config/fish/config.fish").read_text()
        self.assertIn("fish_add_path", fish)
        self.assertNotIn("export", fish)

    def test_running_twice_adds_one_line(self):
        home = self._add("/bin/bash", make=[".bashrc"])
        from shalias import path_manager
        with patch.object(path_manager, "HOME", home), \
             patch.object(path_manager, "BIN_DIR", home / ".shalias" / "bin"), \
             patch.dict(os.environ, {"SHELL": "/bin/bash"}):
            _capture(path_manager._unix_add)
        self.assertEqual((home / ".bashrc").read_text().count(".shalias"), 1)


if __name__ == "__main__":
    unittest.main()
