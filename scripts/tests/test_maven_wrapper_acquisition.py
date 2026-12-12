"""Exercise the Unix launcher with deterministic downloader results and real ZIP checks."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[2]
PROPERTIES_PATH = Path(".mvn/wrapper/maven-wrapper.properties")
PROPERTIES = (ROOT / PROPERTIES_PATH).read_text(encoding="utf-8")
REVIEWED_SHA = PROPERTIES.split("distributionSha256Sum=", 1)[1].strip()
REVIEWED_URL = PROPERTIES.split("distributionUrl=", 1)[1].splitlines()[0]
DISTRIBUTION = "apache-maven-3.10.3"
CACHE_KEY = "13a69af3"

CURL_FIXTURE = """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import sys
import time

control = Path(os.environ["WRAPPER_TEST_CONTROL"])
log = control / "requests"
index = len(log.read_text().splitlines()) if log.exists() else 0
args = sys.argv[1:]
with log.open("a") as out:
    out.write(json.dumps(args) + "\\n")
code, status, content = json.loads((control / "responses").read_text())[index]
target = Path(args[args.index("--output") + 1])
if target.exists():
    sys.exit(96)
if content == "archive":
    shutil.copyfile(os.environ["WRAPPER_TEST_ARCHIVE"], target)
else:
    target.write_bytes(b"partial or unreviewed content")
if content == "hang":
    (control / "ready").touch()
    time.sleep(30)
barrier = os.environ.get("WRAPPER_TEST_BARRIER")
if barrier:
    (Path(barrier) / control.name).touch()
    deadline = time.monotonic() + 10
    while len(list(Path(barrier).iterdir())) < 2:
        if time.monotonic() > deadline:
            sys.exit(97)
        time.sleep(0.01)
print(status)
print("private proxy diagnostics", file=sys.stderr)
sys.exit(code)
"""

MAVEN_FIXTURE = """#!/bin/sh
printf '%s\\n' "$PWD" "$@" >> "$WRAPPER_TEST_CONTROL/maven"
exit "${WRAPPER_TEST_MAVEN_EXIT:-0}"
"""


@unittest.skipUnless(os.name == "posix", "Unix wrapper acquisition")
class MavenWrapperAcquisitionTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "project"
        self.workdir = self.root / "working directory"
        self.workdir.mkdir()
        self.properties = self.project / PROPERTIES_PATH
        self.properties.parent.mkdir(parents=True)
        self.wrapper = self.project / "mvnw"
        self.archive = self.root / "distribution.zip"
        self.cache = self.root / "cache"
        self.cache_parent = self.cache / "wrapper" / "dists" / DISTRIBUTION
        self.entry = self.cache_parent / CACHE_KEY
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.executable(self.bin / "curl", CURL_FIXTURE)
        self.executable(self.bin / "sleep", '#!/bin/sh\nprintf "%s\\n" "$1" >> "$WRAPPER_TEST_CONTROL/backoff"\n')
        unzip = shutil.which("unzip")
        self.assertIsNotNone(unzip)
        self.executable(self.bin / "unzip", '#!/bin/sh\n'
                        'touch "$WRAPPER_TEST_CONTROL/extracted"\n'
                        f'exec "{unzip}" "$@"\n')
        self.env = os.environ.copy()
        for key in ("MVNW_REPOURL", "MVNW_USERNAME", "MVNW_PASSWORD", "MVNW_VERBOSE"):
            self.env.pop(key, None)
        self.env.update(
            PATH=f"{self.bin}{os.pathsep}{self.env['PATH']}",
            MAVEN_USER_HOME=str(self.cache),
            WRAPPER_TEST_ARCHIVE=str(self.archive),
        )
        self.configure_archive()

    @staticmethod
    def executable(path, text):
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def configure_archive(self, *, executable=True, reviewed_pin=False):
        member = zipfile.ZipInfo(f"{DISTRIBUTION}/bin/mvn")
        member.create_system = 3
        member.external_attr = (0o100755 if executable else 0o100644) << 16
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr(member, MAVEN_FIXTURE)
        fixture_sha = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        launcher = (ROOT / "mvnw").read_text(encoding="utf-8")
        self.assertEqual(1, launcher.count(REVIEWED_SHA))
        # Substitute only the pinned digest in the temporary copy. Its real checksum
        # code runs on every fixture, and tests can also exercise the production pin.
        checksum = REVIEWED_SHA if reviewed_pin else fixture_sha
        self.executable(self.wrapper, launcher.replace(REVIEWED_SHA, checksum))
        self.properties.write_text(PROPERTIES.replace(REVIEWED_SHA, checksum), encoding="utf-8")

    def scenario(self, responses, name="control"):
        control = self.root / name
        control.mkdir()
        (control / "responses").write_text(json.dumps(responses), encoding="utf-8")
        return control

    def start(self, control, *args, **env):
        process = subprocess.Popen(
            [self.wrapper, *args], cwd=self.workdir, env={
                **self.env, "WRAPPER_TEST_CONTROL": str(control), **env,
            }, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.addCleanup(self.reap, process)
        return process

    @staticmethod
    def reap(process):
        if process.poll() is None:
            process.terminate()
        process.communicate(timeout=10)

    def run_wrapper(self, control, *args, **env):
        process = self.start(control, *args, **env)
        stdout, stderr = process.communicate(timeout=10)
        self.assertNotIn("private proxy diagnostics", stdout + stderr)
        return process.returncode, stderr

    def assert_requests(self, control, count):
        log = control / "requests"
        requests = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        self.assertEqual(count, len(requests))
        for args in requests:
            self.assertEqual(
                ["-q", "--silent", "--fail", "--proto", "=https", "--tlsv1.2", "--http1.1",
                 "--connect-timeout", "5", "--max-time", "20", "--retry", "0", "--output"],
                args[:14],
            )
            self.assertEqual(
                ["--write-out", "%{http_code}\\n", "--url", REVIEWED_URL], args[15:],
            )
            self.assertEqual(self.cache_parent, Path(args[14]).parent.parent)

    def assert_clean(self):
        self.assertEqual([], list(self.cache_parent.glob(".mvnw-download.*")))

    def assert_uninstalled(self, control):
        self.assert_clean()
        self.assertFalse(self.entry.exists())
        self.assertFalse((control / "maven").exists())

    def test_cold_success_then_offline_cache_hit_preserves_arguments_and_cwd(self):
        cold = self.scenario([(0, "200", "archive")], "cold")
        args = ("-B", "-Dname=spaced value", "verify", "*")
        status, stderr = self.run_wrapper(cold, *args)
        self.assertEqual(0, status, stderr)
        self.assertIn("verified the reviewed distribution SHA-256", stderr)
        self.assertEqual([str(self.workdir), *args], (cold / "maven").read_text().splitlines())
        self.assert_requests(cold, 1)
        self.assertEqual(REVIEWED_URL, (self.entry / "mvnw.url").read_text().strip())
        self.assert_clean()

        warm = self.scenario([], "warm")
        status, stderr = self.run_wrapper(warm, *args)
        self.assertEqual(0, status, stderr)
        self.assert_requests(warm, 0)
        self.assertFalse((warm / "extracted").exists())
        self.assertEqual([str(self.workdir), *args], (warm / "maven").read_text().splitlines())

    def test_http_503_recovers_on_second_attempt(self):
        control = self.scenario([(22, "503", "partial"), (0, "200", "archive")])
        status, stderr = self.run_wrapper(control)
        self.assertEqual(0, status, stderr)
        self.assertIn("curl_exit=22 http_status=503 attempt=1/3", stderr)
        self.assertIn("curl_exit=0 http_status=200 attempt=2/3", stderr)
        self.assertEqual("1\n", (control / "backoff").read_text())
        self.assert_requests(control, 2)
        self.assert_clean()

    def test_incomplete_transfer_and_timeout_recover_within_three_attempts(self):
        control = self.scenario([(56, "200", "partial"), (28, "000", "partial"), (0, "200", "archive")])
        status, stderr = self.run_wrapper(control)
        self.assertEqual(0, status, stderr)
        self.assertIn("curl_exit=56 http_status=200 attempt=1/3", stderr)
        self.assertIn("curl_exit=28 http_status=000 attempt=2/3", stderr)
        self.assertEqual("1\n2\n", (control / "backoff").read_text())
        self.assert_requests(control, 3)
        self.assert_clean()

    def test_truncated_transfers_exhaust_budget_before_extraction(self):
        control = self.scenario([(18, "200", "partial")] * 3)
        status, stderr = self.run_wrapper(control)
        self.assertNotEqual(0, status)
        self.assertIn("exhausted retry budget (curl_exit=18 http_status=200 attempt=3/3)", stderr)
        self.assertEqual("1\n2\n", (control / "backoff").read_text())
        self.assert_requests(control, 3)
        self.assertFalse((control / "extracted").exists())
        self.assert_uninstalled(control)

    def test_permanent_failures_and_unexpected_http_status_are_terminal(self):
        cases = [(22, "404"), (22, "429"), (60, "000"), (35, "000"), (6, "000"),
                 (7, "000"), (23, "200"), (56, "000"), (0, "302"), (0, "206")]
        for code, http in cases:
            with self.subTest(code=code, http=http):
                control = self.scenario([(code, http, "partial")], f"case-{code}-{http}")
                status, stderr = self.run_wrapper(control)
                self.assertNotEqual(0, status)
                self.assertIn(f"transfer failed (curl_exit={code} http_status={http} attempt=1/3)", stderr)
                self.assert_requests(control, 1)
                self.assertFalse((control / "backoff").exists())
                self.assertFalse((control / "extracted").exists())
                self.assert_uninstalled(control)

    def test_missing_malformed_or_other_valid_shaped_checksum_stops_before_transfer(self):
        self.configure_archive(reviewed_pin=True)
        for index, value in enumerate(("", "distributionSha256Sum=invalid\n",
                                       "distributionSha256Sum=" + "0" * 64 + "\n")):
            with self.subTest(value=value):
                self.properties.write_text(
                    PROPERTIES.replace(f"distributionSha256Sum={REVIEWED_SHA}\n", value), encoding="utf-8",
                )
                control = self.scenario([], f"checksum-{index}")
                status, stderr = self.run_wrapper(control, distributionSha256Sum=REVIEWED_SHA)
                self.assertNotEqual(0, status)
                self.assertIn("requires the reviewed distribution SHA-256 pin", stderr)
                self.assert_requests(control, 0)
                self.assert_uninstalled(control)

    def test_wrong_archive_is_neither_extracted_nor_executed(self):
        self.configure_archive(reviewed_pin=True)
        control = self.scenario([(0, "200", "archive")])
        status, stderr = self.run_wrapper(control)
        self.assertNotEqual(0, status)
        self.assertIn("distribution SHA-256 mismatch", stderr)
        self.assert_requests(control, 1)
        self.assertFalse((control / "extracted").exists())
        self.assert_uninstalled(control)

    def test_verified_zip_without_executable_maven_is_terminal(self):
        self.configure_archive(executable=False)
        control = self.scenario([(0, "200", "archive")])
        status, stderr = self.run_wrapper(control)
        self.assertNotEqual(0, status)
        self.assertIn("unexpected contents in the verified ZIP", stderr)
        self.assert_requests(control, 1)
        self.assertTrue((control / "extracted").exists())
        self.assert_uninstalled(control)

    def test_termination_stops_downloader_and_removes_partial_zip(self):
        control = self.scenario([(0, "200", "hang")])
        process = self.start(control)
        deadline = time.monotonic() + 10
        while not (control / "ready").exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue((control / "ready").exists())
        process.terminate()
        _, stderr = process.communicate(timeout=5)
        self.assertEqual(143, process.returncode, stderr)
        self.assert_requests(control, 1)
        self.assertFalse((control / "extracted").exists())
        self.assert_uninstalled(control)

    def test_two_competing_cold_installs_leave_one_complete_cache_entry(self):
        barrier = self.root / "barrier"
        barrier.mkdir()
        controls = [self.scenario([(0, "200", "archive")], name) for name in ("left", "right")]
        processes = [self.start(control, WRAPPER_TEST_BARRIER=str(barrier)) for control in controls]
        for control, process in zip(controls, processes):
            _, stderr = process.communicate(timeout=15)
            self.assertEqual(0, process.returncode, stderr)
            self.assert_requests(control, 1)
            self.assertTrue((control / "maven").exists())
        self.assert_clean()
        self.assertEqual(["bin", "mvnw.url"], sorted(path.name for path in self.entry.iterdir()))

    def test_unexpected_cache_entry_fails_without_execution_or_download(self):
        executable = self.entry / "bin" / "mvn"
        executable.parent.mkdir(parents=True)
        self.executable(executable, MAVEN_FIXTURE)
        control = self.scenario([])
        status, stderr = self.run_wrapper(control)
        self.assertNotEqual(0, status)
        self.assertIn("unexpected distribution cache entry", stderr)
        self.assert_requests(control, 0)
        self.assertFalse((control / "maven").exists())
        self.assertTrue(executable.exists())

    def test_missing_unzip_fails_before_download_without_tar_fallback(self):
        path = self.root / "no-unzip"
        path.mkdir()
        for tool in ("uname", "dirname", "basename", "tr", "curl"):
            (path / tool).symlink_to(shutil.which(tool))
        control = self.scenario([])
        status, stderr = self.run_wrapper(control, PATH=str(path))
        self.assertNotEqual(0, status)
        self.assertIn("requires unzip to acquire the reviewed ZIP", stderr)
        self.assert_requests(control, 0)
        self.assert_uninstalled(control)

    def test_repository_override_and_unexpected_configured_url_are_rejected(self):
        override = self.scenario([], "override")
        status, stderr = self.run_wrapper(override, MVNW_REPOURL="https://private.invalid/repo",
                                          MVNW_VERBOSE="debug")
        self.assertNotEqual(0, status)
        self.assertIn("forbids MVNW_REPOURL", stderr)
        self.assertNotIn("private.invalid", stderr)
        self.assert_requests(override, 0)

        self.properties.write_text(PROPERTIES.replace(REVIEWED_URL, "https://private.invalid/source"),
                                   encoding="utf-8")
        config = self.scenario([], "config")
        status, stderr = self.run_wrapper(config)
        self.assertNotEqual(0, status)
        self.assertIn("requires the reviewed Maven Central ZIP URL", stderr)
        self.assertNotIn("private.invalid", stderr)
        self.assert_requests(config, 0)
        self.assert_uninstalled(config)

    def test_maven_failure_is_returned_without_bootstrap_retry(self):
        control = self.scenario([(0, "200", "archive")])
        status, stderr = self.run_wrapper(control, "-B", "verify", WRAPPER_TEST_MAVEN_EXIT="17")
        self.assertEqual(17, status, stderr)
        self.assert_requests(control, 1)
        self.assertFalse((control / "backoff").exists())
        self.assertEqual([str(self.workdir), "-B", "verify"], (control / "maven").read_text().splitlines())
        self.assert_clean()


if __name__ == "__main__":
    unittest.main()
