import io
import json
import os
import plistlib
import tempfile
import unittest
import urllib.error
from unittest import mock

from tabnap import macapp, updates


class Versions(unittest.TestCase):
    def test_newer(self):
        self.assertTrue(updates.newer("0.10.0", "0.9.3"))
        self.assertTrue(updates.newer("v1.0", "0.9"))
        self.assertFalse(updates.newer("0.2.0", "0.2.0"))
        self.assertFalse(updates.newer("nightly", "0.1.0"))
        self.assertFalse(updates.newer("", "0.1.0"))


class FetchLatest(unittest.TestCase):
    def answer(self, body):
        return mock.patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(body).encode()))

    def test_reads_the_release(self):
        with self.answer({"tag_name": "v0.3.0", "body": "- new", "html_url": "https://x/r"}):
            got = updates.fetch_latest()
        self.assertEqual((got["version"], got["tag"], got["notes"]), ("0.3.0", "v0.3.0", "- new"))

    def test_ignores_tags_that_are_not_versions(self):
        with self.answer({"tag_name": "v1; rm -rf ~"}):
            self.assertIsNone(updates.fetch_latest())


class HowInstalled(unittest.TestCase):
    def receipt(self, text):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "uv-receipt.toml"), "w") as fh:
            fh.write(text)
        return d

    def test_uv_tool_from_git(self):
        d = self.receipt('[tool]\nrequirements = [{ name = "tabnap", git = "https://github.com/rhuthik/tabnap" }]\n')
        self.assertEqual(updates.how_installed(d), "uv")

    def test_editable_checkout_is_left_alone(self):
        d = self.receipt('[tool]\nrequirements = [{ name = "tabnap", editable = "/src/tabnap" }]\n')
        self.assertEqual(updates.how_installed(d), "local")

    def test_pipx_and_other(self):
        self.assertEqual(updates.how_installed("/Users/a/.local/pipx/venvs/tabnap"), "pipx")
        self.assertEqual(updates.how_installed(tempfile.mkdtemp()), "other")

    def test_install_command_pins_the_tag(self):
        with mock.patch("tabnap.groups.find_binary", return_value="/bin/uv"):
            argv = updates.install_command("v0.3.0", "uv")
        self.assertEqual(argv[:3], ["/bin/uv", "tool", "install"])
        self.assertTrue(argv[-1].endswith("https://github.com/rhuthik/tabnap/archive/refs/tags/v0.3.0.tar.gz"))
        self.assertIsNone(updates.install_command("v0.3.0", "local"))
        with mock.patch("tabnap.groups.find_binary", return_value="/bin/uv"):
            argv = updates.install_command("v0.3.0", "uv", wheelhouse="/tmp/wh")
        self.assertIn("--no-index", argv)  # from the release's wheelhouse: PyPI is never asked
        self.assertEqual(argv[argv.index("--find-links") + 1], "/tmp/wh")
        self.assertTrue(argv[-1].startswith("tabnap") and argv[-1].endswith("==0.3.0"))
        with self.assertRaises(ValueError):
            updates.install_command("main", "uv")


class Wheelhouse(unittest.TestCase):
    def tarball(self, members):
        import tarfile
        d = tempfile.mkdtemp()
        path = os.path.join(d, "wh.tar.gz")
        with tarfile.open(path, "w:gz") as tar:
            for name, data in members.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return open(path, "rb").read()

    def fetch(self, body):
        into = tempfile.mkdtemp()
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(body)):
            return updates.fetch_wheelhouse("v0.3.0", into), into

    def test_unpacks_the_wheels(self):
        got, into = self.fetch(self.tarball({"wheelhouse/tabnap-0.3.0-py3-none-any.whl": b"x"}))
        self.assertEqual(got, os.path.join(into, "wheelhouse"))

    def test_refuses_paths_out_of_the_folder(self):
        got, into = self.fetch(self.tarball({"../evil.whl": b"x"}))
        self.assertIsNone(got)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(into), "evil.whl")))

    def test_no_wheelhouse_on_the_release(self):
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("u", 404, "nf", {}, None)):
            self.assertIsNone(updates.fetch_wheelhouse("v0.3.0", tempfile.mkdtemp()))


class AppBundle(unittest.TestCase):
    def test_info_plist_registers_the_url_scheme(self):
        info = plistlib.loads(macapp.info_plist("0.2.0", "/Users/a & b/.local/bin/tabnap").encode())
        self.assertEqual(info["CFBundleURLTypes"][0]["CFBundleURLSchemes"], ["tabnap"])
        self.assertEqual(info["TabnapCLI"], "/Users/a & b/.local/bin/tabnap")
        self.assertEqual(info["CFBundleShortVersionString"], "0.2.0")


class Server(unittest.TestCase):
    """The HTTP layer itself: every page and read endpoint answers (a broken handler breaks them all)."""

    def test_pages_and_reads_answer(self):
        import asyncio
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        from tabnap import server
        from tabnap.config import Config

        class FakeEngine:
            cfg, terminals, port = Config(), [], 0
            state = {"onboarded": "", "update": {}}

            def snapshot(self):
                return {"sessions": []}

            def update_info(self):
                return {"current": "0", "available": False}

        loop = asyncio.new_event_loop()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(FakeEngine(), loop, "tok"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            for path in ("/app", "/panel", "/api/state", "/api/setup", "/api/update", "/api/config"):
                with urllib.request.urlopen(f"{base}{path}?t=tok", timeout=10) as r:
                    self.assertEqual(r.status, 200, path)
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(f"{base}/app?t=wrong", timeout=10)
        finally:
            httpd.shutdown()
            loop.close()


class PageScripts(unittest.TestCase):
    """The pages' inline scripts parse (a syntax error blanks the whole window). Needs node; skipped without."""

    def test_scripts_parse(self):
        import shutil
        import subprocess
        from importlib import resources
        from tabnap.groups import find_binary
        node = shutil.which("node") or find_binary("node")
        if not node:
            self.skipTest("node not installed")
        for page in ("app.html", "panel.html"):
            text = resources.files("tabnap").joinpath(page).read_text("utf-8")
            script = text[text.index("<script>") + 8:text.rindex("</script>")]
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
                fh.write(script)
            out = subprocess.run([node, "--check", fh.name], capture_output=True, text=True)
            os.unlink(fh.name)
            self.assertEqual(out.returncode, 0, f"{page}: {out.stderr[-400:]}")


class AppStaysPut(unittest.TestCase):
    """The bundle isn't rebuilt (and re-signed, which would make macOS ask about iTerm2 again) unless the
    window itself changed."""

    def test_current_until_the_window_changes(self):
        d = tempfile.mkdtemp()
        with mock.patch.object(macapp, "FINGERPRINT_FILE", os.path.join(d, "fp")), \
                mock.patch.object(macapp, "APP", d):
            self.assertFalse(macapp.is_current())
            with open(macapp.FINGERPRINT_FILE, "w") as fh:
                fh.write(macapp.fingerprint())
            self.assertTrue(macapp.is_current())
            with mock.patch.object(macapp, "APP_VERSION", "999"):
                self.assertFalse(macapp.is_current())


if __name__ == "__main__":
    unittest.main()
