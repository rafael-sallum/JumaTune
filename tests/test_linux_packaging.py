import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LINUX_PACKAGING = PROJECT_ROOT / "packaging" / "linux"


class LinuxPackagingTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.home = self.root / "home"
        self.data_home = self.root / "data"
        self.config_home = self.root / "config"
        self.state_home = self.root / "state"
        self.fake_bin = self.root / "fake-bin"
        self.cache_log = self.root / "cache.log"
        for directory in (
            self.home,
            self.data_home,
            self.config_home,
            self.fake_bin,
            self.state_home,
        ):
            directory.mkdir(parents=True)
        self._create_fake_requirements()
        self.environment = os.environ.copy()
        self.environment.update(
            {
                "HOME": str(self.home),
                "XDG_DATA_HOME": str(self.data_home),
                "XDG_CONFIG_HOME": str(self.config_home),
                "XDG_STATE_HOME": str(self.state_home),
                "PATH": "{}:/usr/bin:/bin".format(self.fake_bin),
                "JUMATUNE_CACHE_LOG": str(self.cache_log),
            }
        )

    def tearDown(self):
        self.temporary_directory.cleanup()

    def _write_executable(self, path, content):
        path.write_text(content, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def _create_fake_requirements(self):
        installed_python = """#!{python}
import os
import sys
from pathlib import Path
if sys.argv[1:3] == [\"-m\", \"pip\"]:
    if os.environ.get(\"JUMATUNE_FAKE_PIP_FAIL\"):
        raise SystemExit(1)
    command = Path(sys.argv[0]).with_name(\"jumatune\")
    command.write_text(\"#!/bin/sh\\nexit 0\\n\", encoding=\"utf-8\")
    command.chmod(0o755)
    raise SystemExit(0)
raise SystemExit(0)
""".format(python=sys.executable)
        fake_python = """#!{python}
import sys
from pathlib import Path
if sys.argv[1:3] == [\"-m\", \"venv\"] and \"--help\" not in sys.argv:
    destination = Path(sys.argv[-1])
    binary = destination / \"bin\"
    binary.mkdir(parents=True)
    runner = binary / \"python\"
    runner.write_text({installed_python!r}, encoding=\"utf-8\")
    runner.chmod(0o755)
raise SystemExit(0)
""".format(python=sys.executable, installed_python=installed_python)
        self._write_executable(self.fake_bin / "python3", fake_python)
        for command in ("mpv", "yt-dlp", "desktop-file-validate"):
            self._write_executable(self.fake_bin / command, "#!/bin/sh\nexit 0\n")
        self._write_executable(
            self.fake_bin / "gtk-update-icon-cache",
            """#!/bin/sh
printf 'icon:%s\n' "$*" >> "$JUMATUNE_CACHE_LOG"
exit "${JUMATUNE_ICON_CACHE_EXIT:-0}"
""",
        )
        self._write_executable(
            self.fake_bin / "update-desktop-database",
            """#!/bin/sh
printf 'desktop:%s\n' "$*" >> "$JUMATUNE_CACHE_LOG"
exit "${JUMATUNE_DESKTOP_CACHE_EXIT:-0}"
""",
        )

    def _run(self, script, *arguments):
        return subprocess.run(
            ["/bin/bash", str(LINUX_PACKAGING / script)] + list(arguments),
            cwd=str(self.root),
            env=self.environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            check=False,
        )

    def test_install_and_reinstall_are_isolated_and_preserve_user_data(self):
        user_data = self.config_home / "jumatune" / "history.json"
        user_data.parent.mkdir()
        user_data.write_text('{"items": []}', encoding="utf-8")

        first = self._run("install.sh")
        second = self._run("install.sh")

        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        launcher = self.home / ".local" / "bin" / "jumatune"
        self.assertTrue(launcher.is_symlink())
        target = Path(os.readlink(str(launcher)))
        self.assertEqual(
            target,
            self.data_home / "jumatune" / "current" / "venv" / "bin" / "jumatune",
        )
        self.assertNotIn(str(PROJECT_ROOT), str(target))
        self.assertNotIn(".venv", str(target))
        desktop = (self.data_home / "applications" / "jumatune.desktop").read_text(
            encoding="utf-8"
        )
        self.assertIn('Exec="{}" tray'.format(launcher), desktop)
        self.assertIn("TryExec={}".format(launcher), desktop)
        self.assertNotIn('TryExec="{}"'.format(launcher), desktop)
        self.assertIn("Icon=jumatune", desktop)
        self.assertIn("Terminal=false", desktop)
        self.assertNotIn("@JUMATUNE_EXECUTABLE@", desktop)
        self.assertTrue(
            (self.data_home / "icons/hicolor/scalable/apps/jumatune.svg").is_file()
        )
        self.assertTrue((self.data_home / "jumatune/uninstall.sh").is_file())
        current_runtime = self.data_home / "jumatune/current"
        self.assertTrue(current_runtime.is_symlink())
        self.assertEqual(
            len(list((self.data_home / "jumatune/runtimes").iterdir())), 1
        )
        self.assertEqual(user_data.read_text(encoding="utf-8"), '{"items": []}')
        self.assertFalse(list(self.data_home.glob(".jumatune-backup.*")))
        cache_log = self.cache_log.read_text(encoding="utf-8")
        self.assertIn(
            "icon:-f -t -q {}".format(self.data_home / "icons/hicolor"),
            cache_log,
        )
        self.assertIn(
            "desktop:-q {}".format(self.data_home / "applications"), cache_log
        )

    def test_missing_desktop_cache_tools_do_not_fail_installation(self):
        (self.fake_bin / "gtk-update-icon-cache").unlink()
        (self.fake_bin / "update-desktop-database").unlink()
        for command in (
            "cat",
            "chmod",
            "cp",
            "dirname",
            "find",
            "install",
            "ln",
            "mkdir",
            "mktemp",
            "mv",
            "rm",
            "sed",
        ):
            executable = shutil.which(command)
            self.assertIsNotNone(executable)
            (self.fake_bin / command).symlink_to(executable)
        self.environment["PATH"] = str(self.fake_bin)

        result = self._run("install.sh")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.data_home / "jumatune/current").is_symlink())
        self.assertFalse(self.cache_log.exists())

    def test_desktop_cache_failures_do_not_fail_installation(self):
        self.environment["JUMATUNE_ICON_CACHE_EXIT"] = "1"
        self.environment["JUMATUNE_DESKTOP_CACHE_EXIT"] = "1"

        result = self._run("install.sh")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("could not update the JumaTune icon cache", result.stderr)
        self.assertIn("could not update the desktop application database", result.stderr)
        self.assertTrue((self.data_home / "jumatune/current").is_symlink())

    def test_uninstall_preserves_data_and_purge_removes_it(self):
        user_data = self.config_home / "jumatune" / "state.json"
        log_file = self.state_home / "jumatune" / "jumatune.log"
        user_data.parent.mkdir()
        user_data.write_text("{}", encoding="utf-8")
        log_file.parent.mkdir()
        log_file.write_text("diagnostic", encoding="utf-8")
        self.assertEqual(self._run("install.sh").returncode, 0)

        uninstall = self._run("uninstall.sh")

        self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
        self.assertTrue(user_data.exists())
        self.assertTrue(log_file.exists())
        self.assertFalse((self.data_home / "jumatune").exists())
        self.assertFalse((self.home / ".local/bin/jumatune").exists())

        self.assertEqual(self._run("install.sh").returncode, 0)
        purge = self._run("uninstall.sh", "--purge")
        self.assertEqual(purge.returncode, 0, purge.stderr)
        self.assertFalse(user_data.parent.exists())
        self.assertFalse(log_file.parent.exists())

    def test_failed_reinstall_preserves_previous_runtime(self):
        self.assertEqual(self._run("install.sh").returncode, 0)
        marker = (self.data_home / "jumatune/current").resolve() / "installed-version"
        marker.write_text("previous", encoding="utf-8")
        self.environment["JUMATUNE_FAKE_PIP_FAIL"] = "1"

        failed_update = self._run("install.sh")

        self.assertNotEqual(failed_update.returncode, 0)
        self.assertEqual(marker.read_text(encoding="utf-8"), "previous")
        self.assertFalse(list(self.data_home.glob(".jumatune-install.*")))

    def test_packaging_has_no_developer_home_or_project_venv_dependency(self):
        pyproject = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = "0.7.0"', pyproject)
        for path in LINUX_PACKAGING.rglob("*"):
            if not path.is_file():
                continue
            content = path.read_text(encoding="utf-8")
            developer_home = "/home/" + "rafaelsallum"
            self.assertNotIn(developer_home, content)
            self.assertNotIn("$project_dir/.venv", content)
        installer = (LINUX_PACKAGING / "install.sh").read_text(encoding="utf-8")
        self.assertNotIn("pip install -e", installer)
        self.assertIn("--system-site-packages", installer)


if __name__ == "__main__":
    unittest.main()
