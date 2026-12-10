import subprocess
import time
import unittest
from unittest import mock

from tabnap import onboard


class ItermInstallJob(unittest.TestCase):
    def setUp(self):
        onboard.job.update(state="idle", step="", done=0, total=0, error="")

    def wait(self):
        for _ in range(100):
            if onboard.job["state"] != "running":
                return
            time.sleep(0.02)

    def test_runs_in_the_background_and_reports_done(self):
        with mock.patch.object(onboard, "install_iterm", side_effect=lambda: time.sleep(0.1)):
            self.assertTrue(onboard.start_iterm_install())
            self.assertFalse(onboard.start_iterm_install())  # one at a time
            self.assertEqual(onboard.job["state"], "running")
            self.wait()
        self.assertEqual(onboard.job["state"], "done")

    def test_failure_is_reported(self):
        with mock.patch.object(onboard, "install_iterm", side_effect=RuntimeError("no network")):
            onboard.start_iterm_install()
            self.wait()
        self.assertEqual((onboard.job["state"], onboard.job["error"]), ("failed", "no network"))


class Signature(unittest.TestCase):
    def run_codesign(self, verify_rc, team):
        def fake(argv, **_):
            if "--verify" in argv:
                return subprocess.CompletedProcess(argv, verify_rc, "", "bad" if verify_rc else "")
            return subprocess.CompletedProcess(argv, 0, "", f"TeamIdentifier={team}\n")
        return mock.patch("subprocess.run", side_effect=fake)

    def test_accepts_only_iterm2s_developer(self):
        with self.run_codesign(0, onboard.ITERM_TEAM):
            onboard.check_signature("/x/iTerm.app")
        with self.run_codesign(0, "SOMEONEELSE"), self.assertRaises(RuntimeError):
            onboard.check_signature("/x/iTerm.app")
        with self.run_codesign(1, onboard.ITERM_TEAM), self.assertRaises(RuntimeError):
            onboard.check_signature("/x/iTerm.app")


if __name__ == "__main__":
    unittest.main()
