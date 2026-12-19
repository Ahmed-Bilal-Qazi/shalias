import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import tempfile

sys.path.insert(0, str(Path(__file__).parent.parent))

UNIX    = sys.platform != "win32"
WINDOWS = sys.platform == "win32"


class TestLauncher(unittest.TestCase):

    def setUp(self):
        self._td  = tempfile.TemporaryDirectory()
        self.bin  = Path(self._td.name) / "bin"
        self.bin.mkdir()

    def tearDown(self):
        self._td.cleanup()

    def _write(self, alias, entry):
        with patch("shalias.launcher.BIN_DIR", self.bin):
            from shalias.launcher import write_launcher
            return write_launcher(alias, entry)

    @unittest.skipUnless(UNIX, "Unix only")
    def test_run_launcher_created(self):
        entry = {"type": "run", "script": "/home/user/app.py",
                 "interpreter": "python3", "env": {}, "cwd": ""}
        launcher = self._write("myapp", entry)
        self.assertTrue(launcher.exists())
        content = launcher.read_text()
        self.assertIn("python3",        content)
        self.assertIn("/home/user/app.py", content)

    @unittest.skipUnless(UNIX, "Unix only")
    def test_launcher_is_executable(self):
        entry = {"type": "run", "script": "/tmp/x.py",
                 "interpreter": "python3", "env": {}, "cwd": ""}
        launcher = self._write("x", entry)
        self.assertTrue(launcher.stat().st_mode & 0o111)

    @unittest.skipUnless(UNIX, "Unix only")
    def test_env_vars_baked_in(self):
        entry = {"type": "run", "script": "/tmp/s.py",
                 "interpreter": "python3",
                 "env": {"PORT": "8080", "DEBUG": "true"}, "cwd": ""}
        launcher = self._write("srv", entry)
        content = launcher.read_text()
        self.assertIn("export PORT='8080'",  content)
        self.assertIn("export DEBUG='true'", content)

    @unittest.skipUnless(UNIX, "Unix only")
    def test_inline_launcher(self):
        entry = {"type": "inline", "target": "git status && git log --oneline",
                 "env": {}, "cwd": ""}
        launcher = self._write("gst", entry)
        self.assertIn("git status", launcher.read_text())

    @unittest.skipUnless(UNIX, "Unix only")
    def test_chain_launcher(self):
        entry = {"type": "chain", "chain": ["test", "build", "deploy"],
                 "env": {}, "cwd": ""}
        launcher = self._write("release", entry)
        content = launcher.read_text()
        for step in ("test", "build", "deploy"):
            self.assertIn(step, content)

    @unittest.skipUnless(UNIX, "Unix only")
    def test_remove_launcher(self):
        entry = {"type": "run", "script": "/tmp/a.py",
                 "interpreter": "python3", "env": {}, "cwd": ""}
        self._write("gone", entry)
        self.assertTrue((self.bin / "gone").exists())
        with patch("shalias.launcher.BIN_DIR", self.bin):
            from shalias.launcher import remove_launcher
            remove_launcher("gone")
        self.assertFalse((self.bin / "gone").exists())

    @unittest.skipUnless(UNIX, "Unix only")
    def test_unknown_type_raises(self):
        entry = {"type": "bogus", "env": {}, "cwd": ""}
        with self.assertRaises(ValueError):
            self._write("bad", entry)

    @unittest.skipUnless(UNIX, "Unix only")
    def test_no_tracking_preamble(self):
        entry = {"type": "run", "script": "/tmp/x.py",
                 "interpreter": "python3", "env": {}, "cwd": ""}
        content = self._write("x", entry).read_text()
        self.assertNotIn("_track", content)


class TestWindowsLauncher(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.bin = Path(self._td.name) / "bin"
        self.bin.mkdir()

    def tearDown(self):
        self._td.cleanup()

    def _write(self, alias, entry):
        with patch("shalias.launcher.BIN_DIR", self.bin):
            from shalias.launcher import write_launcher
            return write_launcher(alias, entry)

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_bat_created(self):
        entry = {"type": "run", "script": r"C:\scripts\app.py",
                 "interpreter": "python", "env": {}, "cwd": ""}
        launcher = self._write("myapp", entry)
        self.assertTrue(launcher.exists())
        self.assertEqual(launcher.suffix, ".bat")

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_bat_starts_with_echo_off(self):
        entry = {"type": "run", "script": r"C:\s\x.py",
                 "interpreter": "python", "env": {}, "cwd": ""}
        content = self._write("x", entry).read_text()
        self.assertTrue(content.startswith("@echo off"))

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_bat_forwards_args(self):
        entry = {"type": "run", "script": r"C:\s\x.py",
                 "interpreter": "python", "env": {}, "cwd": ""}
        content = self._write("x", entry).read_text()
        self.assertIn("%*", content)

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_bat_env_vars_baked_in(self):
        entry = {"type": "run", "script": r"C:\s\srv.py",
                 "interpreter": "python",
                 "env": {"PORT": "8080"}, "cwd": ""}
        content = self._write("srv", entry).read_text()
        self.assertIn('set "PORT=8080"', content)

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_bat_cwd_uses_cd_slash_d(self):
        entry = {"type": "run", "script": r"C:\proj\x.py",
                 "interpreter": "python", "env": {}, "cwd": "script"}
        content = self._write("x", entry).read_text()
        self.assertIn("cd /d", content)

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_bat_inline(self):
        entry = {"type": "inline", "target": "git status", "env": {}, "cwd": ""}
        content = self._write("gst", entry).read_text()
        self.assertIn("git status", content)

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_bat_chain_uses_call(self):
        entry = {"type": "chain", "chain": ["build", "deploy"],
                 "env": {}, "cwd": ""}
        content = self._write("release", entry).read_text()
        self.assertIn("call",   content)
        self.assertIn("build",  content)
        self.assertIn("deploy", content)

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_remove_launcher_deletes_bat(self):
        entry = {"type": "run", "script": r"C:\s\a.py",
                 "interpreter": "python", "env": {}, "cwd": ""}
        self._write("gone", entry)
        self.assertTrue((self.bin / "gone.bat").exists())
        with patch("shalias.launcher.BIN_DIR", self.bin):
            from shalias.launcher import remove_launcher
            remove_launcher("gone")
        self.assertFalse((self.bin / "gone.bat").exists())

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_unknown_type_raises(self):
        entry = {"type": "bogus", "env": {}, "cwd": ""}
        with self.assertRaises(ValueError):
            self._write("bad", entry)

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_no_tracking_preamble(self):
        entry = {"type": "run", "script": r"C:\s\x.py",
                 "interpreter": "python", "env": {}, "cwd": ""}
        content = self._write("x", entry).read_text()
        self.assertNotIn("_track", content)


    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_windows_writes_bash_shim_beside_bat(self):
        entry = {"type": "inline", "target": "echo hi", "env": {}, "cwd": ""}
        bat = self._write("gst", entry)
        shim = self.bin / "gst"
        self.assertEqual(bat.name, "gst.bat")
        self.assertTrue(shim.exists())
        self.assertIn(b'cygpath -w', shim.read_bytes())
        self.assertIn(b'wslpath -w', shim.read_bytes())
        self.assertNotIn(b"\r\n", shim.read_bytes())  # bash chokes on CRLF

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_windows_disable_parks_the_shim_too(self):
        entry = {"type": "inline", "target": "echo hi", "env": {}, "cwd": ""}
        self._write("gst", entry)
        with patch("shalias.launcher.BIN_DIR", self.bin):
            from shalias.launcher import set_enabled, remove_launcher
            set_enabled("gst", False)
            self.assertFalse((self.bin / "gst").exists())
            self.assertTrue((self.bin / "gst.disabled").exists())
            set_enabled("gst", True)
            self.assertTrue((self.bin / "gst").exists())
            remove_launcher("gst")
        self.assertEqual(list(self.bin.iterdir()), [])


    # Run the launcher for real: escaping bugs only show up when the shell reads it.

    def _run_awkward(self, dirname):
        import subprocess
        folder = Path(self._td.name) / dirname
        folder.mkdir()
        script = folder / "echo_args.py"
        script.write_text("import sys; print('ok', *sys.argv[1:])")
        entry = {"type": "run", "script": str(script), "interpreter": sys.executable,
                 "env": {"ODD": "a&b %X% $Y 'q'"}, "cwd": "script"}
        launcher = self._write("odd", entry)
        cmd = ["cmd", "/c", str(launcher), "one"] if WINDOWS else [str(launcher), "one"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "ok one")

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_windows_launcher_survives_awkward_paths(self):
        self._run_awkward("a & b 100% (x)")

    @unittest.skipUnless(UNIX, "Unix only")
    def test_unix_launcher_survives_awkward_paths(self):
        self._run_awkward("a b $HOME it's `x`")


if __name__ == "__main__":
    unittest.main()
