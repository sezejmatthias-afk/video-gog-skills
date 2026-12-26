"""Release checks for a disposable, non-music desktop app. Standard library only."""
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile

CHECK = Path(__file__).with_name("check_release.py").resolve()
APP = {"app.html": "<textarea>新建便笺</textarea>".encode(), "help/start.html": b"<p>Start</p>"}


def sha(body):
    return hashlib.sha256(body).hexdigest()


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="portable-check-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name) / "交付 演练"
        self.base.mkdir()
        self.install = self.base / "App"
        for name, body in APP.items():
            self.put(name, body)
        self.manifest = self.base / "approved.json"
        self.manifest.write_text(json.dumps({"files": {k: sha(v) for k, v in APP.items()}}), "utf8")
        self.package = self.base / "便笺.zip"
        self.bundle()
        self.both = ("--prefix", "Notes", "--manifest", self.manifest, "--installed", self.install)

    def put(self, name, body):
        p = self.install / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
        return p

    def bundle(self, extra=None):
        with zipfile.ZipFile(self.package, "w", zipfile.ZIP_DEFLATED) as z:
            for name, body in {**APP, **(extra or {})}.items():
                z.writestr("Notes/" + name, body)

    def invoke(self, ok, *flags, target=None):
        p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(CHECK),
                            str(target or self.package), *map(str, flags)], cwd=self.base,
                           capture_output=True, encoding="utf8", timeout=20)
        self.assertEqual(p.returncode, 0 if ok else 1, p.stderr[-320:])
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout if ok else p.stderr

    def test_relocated_package_and_installed_marker_read_only(self):
        self.put("channel.txt", b"local")
        args = (*self.both, "--installed-extra", "channel.txt="+sha(b"local"),
                "--sha256", sha(self.package.read_bytes()))
        before = {p: sha(p.read_bytes()) for p in self.base.rglob("*") if p.is_file()}
        detail = json.loads(self.invoke(True, *args))
        self.assertTrue(detail["manifest_match"] and detail["installed_match"] and detail["zip_sha256_checked"])
        self.assertEqual(detail["files"], 2)
        self.assertEqual(before, {p: sha(p.read_bytes()) for p in self.base.rglob("*") if p.is_file()})

    def test_static_scan_does_not_claim_install_or_manifest(self):
        result = json.loads(self.invoke(True, target=self.install))
        self.assertIsNone(result["installed_match"])
        self.assertIsNone(result["manifest_match"])
        self.assertFalse(result["zip_sha256_checked"])

    def test_installed_file_changed_missing_and_added(self):
        self.put("app.html", b"new")
        (self.install / "help/start.html").unlink()
        self.put("extra.bin", b"extra")
        report = json.loads(self.invoke(False, *self.both))
        self.assertTrue(report["manifest_match"])
        self.assertFalse(report["installed_match"])
        self.assertEqual(len(report["findings"]), 1)

    def test_outer_archive_digest_and_unexpected_sibling(self):
        self.invoke(False, "--prefix", "Notes", "--sha256", "0"*64)
        with zipfile.ZipFile(self.package, "a") as z:
            z.writestr("outside", b"not inside prefix")
        self.invoke(False, "--prefix", "Notes")

    def test_manifest_is_independent_even_when_copies_agree(self):
        self.bundle({"app.html": b"updated"})
        self.put("app.html", b"updated")
        detail = json.loads(self.invoke(False, *self.both))
        self.assertFalse(detail["manifest_match"])
        self.assertTrue(detail["installed_match"])

    def test_only_exact_install_extra_accepted(self):
        self.put("flag", b"installed")
        self.invoke(False, *self.both)
        self.invoke(False, *self.both, "--installed-extra", "flag="+sha(b"modified"))
        self.invoke(False, *self.both, "--installed-extra", "app.html="+sha(APP["app.html"]))

    def test_inline_audio_and_manifest_mismatch_together(self):
        self.bundle({"help/start.html": b'<audio src="data:audio/mpeg;base64,QUJDREVGR0g=">'})
        report = json.loads(self.invoke(False, *self.both))
        self.assertTrue(any("音频" in entry for entry in report["findings"]))
        self.assertFalse(report["manifest_match"])
        self.assertFalse(report["installed_match"])

    def test_reviewed_media_changes(self):
        flags = ("--prefix", "Notes", "--reviewed-asset", "example.wav="+sha(b"reviewed"))
        self.invoke(False, *flags)
        self.bundle({"example.wav": b"reviewed"})
        self.invoke(False, "--prefix", "Notes")
        self.invoke(True, *flags)
        self.bundle({"example.wav": b"different"})
        self.invoke(False, *flags)

    def test_reject_state_and_keep_filenames_private(self):
        self.bundle({"userdata/私人数据.txt": b"notes", ".env": b"x", "logs/run.log": b"log"})
        detail = self.invoke(False, "--prefix", "Notes")
        self.assertNotIn("私人数据", detail)
        self.assertGreaterEqual(json.loads(detail)["issue_count"], 3)
        self.assertIn("私人数据", self.invoke(False, "--prefix", "Notes", "--show-paths"))

    def test_credential_across_blocks_and_no_echo(self):
        token = b"sk-" + b"fake9"*8
        body = b" "*(256*1024-8) + token
        self.bundle({"sample.txt": body})
        msg = self.invoke(False, "--prefix", "Notes", "--reviewed-asset", "sample.txt="+sha(body))
        self.assertNotIn(token.decode(), msg)
        self.assertIn("凭据", msg)

    def test_configuration_and_current_home(self):
        self.bundle({"cfg.json": json.dumps({"api_key":"EXAMPLE9"}).encode("utf-16-le"),
                     "paths.txt": str(Path.home()).encode("utf8")})
        info = json.loads(self.invoke(False, "--prefix", "Notes"))
        self.assertGreaterEqual(info["issue_count"], 1)
        self.assertNotIn("EXAMPLE9", str(info))

    def test_code_constants_vs_embedded_key_material(self):
        marker = b"-----BEGIN OPENSSH PRIVATE KEY-----"
        code = b'header = "' + marker + b'"\nurl=f"data:audio/wav;base64,{encoded}"'
        self.bundle({"format.py": code, "style.css": b".sk-toggleable__arrow-hidden{display:none}"})
        self.invoke(True, "--prefix", "Notes")
        self.bundle({"key.pem": marker+b"\n"+b"K"*48+b"\n"})
        self.invoke(False, "--prefix", "Notes")

    def test_reject_links_traversal_and_ambiguous_names(self):
        for name in ("../outside", "C:/root", "AUX.txt", "x:part", "nested/./item",
                     "APP.html", "app.html/x", "help", "help/../here"):
            with self.subTest(name=name):
                self.bundle({name:b"body"})
                self.invoke(False, "--prefix", "Notes")
        self.assertFalse((self.base / "outside").exists())
        self.bundle()
        with zipfile.ZipFile(self.package, "a") as z:
            link = zipfile.ZipInfo("Notes/link")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(link, b"app.html")
        self.invoke(False, "--prefix", "Notes")

    def test_malformed_clear_failure(self):
        self.manifest.write_text('{"files":{},"files":{}}', "utf8")
        self.invoke(False, *self.both)
        self.package.write_bytes(b"no zip")
        self.invoke(False, "--prefix", "Notes")

    def test_uncompressed_budget(self):
        self.bundle({"big.bin": bytes(1024 * 1024)})
        self.invoke(False, "--prefix", "Notes", "--limit-mib", "1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
