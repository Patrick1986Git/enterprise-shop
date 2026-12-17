import importlib.util
import copy
import io
import json
import os
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from datetime import datetime, timedelta
from types import SimpleNamespace
from test_go_advisory_acquisition import NOW, MODIFIED, fixture
from unittest.mock import patch

ROOT = Path(__file__).parents[2]
SPEC = importlib.util.spec_from_file_location('trivy_builder', ROOT / 'scripts/build-trivy-candidate.py')
BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILD)
SPEC = importlib.util.spec_from_file_location('trivy_compatibility', ROOT / 'scripts/verify-trivy-candidate-compatibility.py')
COMPAT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COMPAT)
SPEC = importlib.util.spec_from_file_location('trivy_evidence', ROOT / 'scripts/trivy_candidate_evidence.py')
EVIDENCE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EVIDENCE)
SPEC = importlib.util.spec_from_file_location('trivy_loader', ROOT / 'scripts/load-trivy-candidate.py')
LOAD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LOAD)
REFERENCE_BINARY = COMPAT.REFERENCE_BINARY


class TrivyArtifactHandoffTest(unittest.TestCase):
    HEAD = '45715b196aaf08b4c60d1efd4044efbe5aa2b071'

    def setUp(self):
        self.env = {'GITHUB_REPOSITORY': 'Patrick1986Git/enterprise-shop', 'GITHUB_RUN_ID': '46676304096',
                    'GITHUB_RUN_ATTEMPT': '1', 'TRIVY_COLLECTION_ID': '15503533293',
                    'TRIVY_PAYLOAD_00': '15504877506', 'TRIVY_PAYLOAD_01': '15503213448',
                    'TRIVY_PAYLOAD_02': '', 'TRIVY_PRODUCER_RESULT': 'success'}
        self.handoff = LOAD.publish_handoff(2, self.env, self.HEAD)

    def select(self, attempt='1', **override):
        return LOAD.check_handoff(dict(self.env, GITHUB_RUN_ATTEMPT=attempt,
                                       TRIVY_PRODUCER_HANDOFF=json.dumps(self.handoff)) | override, self.HEAD)

    def test_exact_outputs_are_reused_by_first_and_consumer_only_attempts(self):
        expected = ('1', ['15503533293', '15504877506', '15503213448'])
        self.assertEqual(expected, self.select())
        self.assertEqual(expected, self.select(attempt='5'))

    def test_a_successful_producer_retry_publishes_its_new_ids_and_attempt(self):
        self.handoff = LOAD.publish_handoff(2, dict(self.env, GITHUB_RUN_ATTEMPT='5',
            TRIVY_COLLECTION_ID='200', TRIVY_PAYLOAD_00='201', TRIVY_PAYLOAD_01='202'), self.HEAD)
        self.assertEqual(('5', ['200', '201', '202']), self.select(attempt='5'))
        with self.assertRaisesRegex(ValueError, 'producer attempt'):
            self.select(attempt='4')

    def test_missing_outputs_or_failed_producer_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Missing Trivy producer handoff'):
            self.select(TRIVY_PRODUCER_HANDOFF='')
        for result in ('failure', 'cancelled', 'skipped', ''):
            with self.subTest(result=result), self.assertRaisesRegex(ValueError, 'successful producer'):
                self.select(TRIVY_PRODUCER_RESULT=result)

    def test_missing_duplicate_unexpected_and_invalid_artifact_ids_are_rejected(self):
        for override in ({'TRIVY_COLLECTION_ID': ''}, {'TRIVY_PAYLOAD_00': ''},
                         {'TRIVY_PAYLOAD_01': self.env['TRIVY_PAYLOAD_00']},
                         {'TRIVY_PAYLOAD_02': '123'}, {'TRIVY_PAYLOAD_01': '123extra'},
                         {'TRIVY_PAYLOAD_01': '9007199254740992'}):
            with self.subTest(override=override), self.assertRaisesRegex(ValueError, 'artifact IDs'):
                LOAD.publish_handoff(2, self.env | override, self.HEAD)
        for ids in ([], ['1'], ['1', '1'], ['1', ' 2'], ['1', 2], list(map(str, range(1, 15)))):
            self.handoff['artifact_ids'] = ids
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, 'artifact IDs'):
                self.select()

    def test_other_repository_run_or_candidate_head_cannot_be_selected(self):
        for field in ('repository', 'run', 'head'):
            self.handoff = LOAD.publish_handoff(2, self.env, self.HEAD) | {field: 'wrong'}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'repository, run or checkout HEAD'):
                self.select()


class ArchivedTrivyDatabaseTest(unittest.TestCase):
    # CI #1354 reported this deadline and the attempt-5 check time.
    # The update and download timestamps are synthetic and keep the age below 48 hours at that check.
    METADATA = {'Version': 2, 'UpdatedAt': '2026-12-01T13:06:31Z', 'DownloadedAt': '2026-12-01T15:25:00Z',
                'NextUpdate': '2026-12-02T13:06:31Z'}
    DEADLINE = datetime.fromisoformat(METADATA['NextUpdate'])
    RETRY_TIME = datetime.fromisoformat('2026-12-03T12:03:26+00:00')

    def test_next_update_is_exclusive_even_when_database_is_under_48_hours_old(self):
        self.assertEqual(self.METADATA, EVIDENCE.validate_database(
            self.METADATA, now=self.DEADLINE - timedelta(microseconds=1)))
        for now in (self.DEADLINE, self.RETRY_TIME):
            with self.subTest(now=now), self.assertRaisesRegex(EVIDENCE.DatabaseExpired, 'NextUpdate'):
                EVIDENCE.validate_database(self.METADATA, now=now)

    def test_schema_timestamp_ordering_timezone_and_maximum_interval(self):
        for change in ({'Version': 1}, {'UpdatedAt': 'invalid'}, {'DownloadedAt': None},
                       {'DownloadedAt': '2026-12-01T15:25:00'}, {'UpdatedAt': '2026-12-02T00:00:00Z'},
                       {'NextUpdate': '2026-12-01T13:07:00Z'}, {'NextUpdate': '2026-12-03T13:06:32Z'},
                       {'DownloadedAt': '2026-12-02T13:05:00Z'}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'database') as rejected:
                EVIDENCE.validate_database(self.METADATA | change, now=datetime.fromisoformat('2026-12-01T15:28:00Z'))
            self.assertNotIsInstance(rejected.exception, EVIDENCE.DatabaseExpired)

    def test_forty_eight_hour_age_is_rejected(self):
        limit = datetime.fromisoformat(self.METADATA['UpdatedAt']) + timedelta(hours=48)
        maximum_interval = self.METADATA | {'NextUpdate': limit.isoformat()}
        for now in (limit, limit + timedelta(seconds=1)):
            with self.subTest(now=now), self.assertRaisesRegex(EVIDENCE.DatabaseExpired, '48-hour limit'):
                EVIDENCE.validate_database(maximum_interval, now=now)


class TrivyBuildTest(unittest.TestCase):
    def test_scanner_runtime_stays_outside_the_maven_source_tree(self):
        with patch.dict('os.environ', {'RUNNER_TEMP': '/tmp/runner-proof'}):
            self.assertEqual(Path('/tmp/runner-proof/enterprise-shop-trivy'), BUILD.runtime_directory())
        with patch.dict('os.environ', {'RUNNER_TEMP': str(ROOT / '.tmp')}):
            with self.assertRaisesRegex(ValueError, 'outside the checkout'):
                BUILD.runtime_directory()

    def test_private_read_only_module_cache_can_be_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / 'cache'
            (cache / 'modules').mkdir(parents=True)
            (cache / 'modules/go.mod').write_text('module fixture')
            (cache / 'modules/go.mod').chmod(0o444)
            (cache / 'modules').chmod(0o555)
            BUILD.remove_cache(cache)
            self.assertFalse(cache.exists())

    def test_modified_upstream_archive_is_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            with self.assertRaisesRegex(ValueError, 'upstream source archive'):
                BUILD.prepare(b'altered archive', source)
            self.assertFalse(source.exists())

    @unittest.skipUnless(shutil.which('go'), 'Go is required for readonly package resolution')
    def test_readonly_module_graph_can_pass_with_an_incomplete_package_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = {
                'go.mod': ('module example.test/scanner\n\ngo 1.20\n\nrequire example.test/parent v1.0.0\n\n'
                           'replace example.test/parent => ./parent\nreplace example.test/child => ./child\n'),
                'parent/go.mod': 'module example.test/parent\n\ngo 1.20\n\nrequire example.test/child v1.0.0\n',
                'parent/parent.go': 'package parent\nimport _ "example.test/child"\n',
                'child/go.mod': 'module example.test/child\n\ngo 1.20\n',
                'child/child.go': 'package child\n',
                'cmd/trivy/main.go': 'package main\nimport _ "example.test/parent"\nfunc main() {}\n',
            }
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            env = dict(os.environ, GOTOOLCHAIN='local', GOENV='off', GOWORK='off', GOFLAGS='', GOPROXY='off',
                       GOSUMDB='off', GOCACHE=str(root / 'build-cache'), GOMODCACHE=str(root / 'module-cache'))
            options = dict(cwd=root, env=env, capture_output=True, text=True, timeout=30)
            graph = ['go', 'list', '-mod=readonly', '-m', 'all']
            target = shlex.split(BUILD.READONLY_PACKAGES)
            original = subprocess.run(graph, check=True, **options).stdout
            self.assertIn('example.test/child v1.0.0', original)
            failed = subprocess.run(target, **options)
            self.assertNotEqual(0, failed.returncode)
            self.assertIn('updates to go.mod needed, disabled by -mod=readonly', failed.stderr)
            lock = root / 'go.mod'
            self.assertEqual(files['go.mod'], lock.read_text())
            repaired = files['go.mod'] + '\nrequire example.test/child v1.0.0 // indirect\n'
            lock.write_text(repaired)
            self.assertEqual(original, subprocess.run(graph, check=True, **options).stdout)
            loaded = subprocess.run(target, check=True, **options).stdout
            self.assertIn('"ImportPath": "example.test/child"', loaded)
            self.assertEqual(repaired, lock.read_text())
            self.assertFalse((root / 'go.sum').exists())

    def test_image_is_reproducible_and_contains_only_reviewed_runtime_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / 'contrib').mkdir()
            (source / 'contrib/test.tpl').write_text('template')
            first = BUILD.image_archive(b'ELF fixture', b'CA fixture', source)
            repeat = BUILD.image_archive(b'ELF fixture', b'CA fixture', source)
            self.assertEqual(first, repeat)
            ref, image_id, config, layer, archive, census = first
            self.assertEqual(image_id, 'sha256:' + BUILD.sha(config))
            self.assertEqual(ref, 'local/enterprise-shop-trivy:sha256-' + BUILD.sha(config))
            self.assertEqual({'usr/local/bin/trivy', 'etc/ssl/certs/ca-certificates.crt', 'contrib/test.tpl', 'tmp'}, set(census))
            self.assertEqual({'type': 'directory', 'mode': 0o1777}, census['tmp'])
            parsed = json.loads(config)
            self.assertEqual(['/usr/local/bin/trivy'], parsed['config']['Entrypoint'])
            self.assertEqual(['sha256:' + BUILD.sha(layer)], parsed['rootfs']['diff_ids'])
            with tarfile.open(fileobj=io.BytesIO(archive)) as saved:
                manifest = json.load(saved.extractfile('manifest.json'))
                self.assertEqual(config, saved.extractfile(manifest[0]['Config']).read())
                self.assertEqual(layer, saved.extractfile(manifest[0]['Layers'][0]).read())

    def test_binary_changes_change_image_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            one = BUILD.image_archive(b'one', b'ca', source)
            two = BUILD.image_archive(b'two', b'ca', source)
            self.assertNotEqual(one[1], two[1])

    def test_source_census_distinguishes_fixture_links_without_following_them(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / 'fixture').symlink_to('absent')
            self.assertEqual({'fixture': BUILD.sha(b'symlink:absent')}, BUILD.source_files(source))

    def test_auxiliary_copy_retains_complete_upstream_fixture_link_bytes(self):
        spec = importlib.util.spec_from_file_location('scan_auxiliary', ROOT / 'scripts/scan-auxiliary-containers.py')
        scan = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scan)
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / 'source', Path(directory) / 'target'
            source.mkdir()
            (source / 'dangling-fixture').symlink_to('absent')
            (source / 'file').write_text('upstream bytes')
            (source / 'linked-fixture').symlink_to('file')
            expected = BUILD.source_files(source)
            scan.copy_candidate_evidence(source, target)
            self.assertEqual(expected, BUILD.source_files(target))
            self.assertTrue((target / 'dangling-fixture').is_symlink())

    def test_empty_package_report_is_not_compatible_clean_output(self):
        with self.assertRaisesRegex(ValueError, 'package inventory'):
            COMPAT.packages({'SchemaVersion': 2, 'Trivy': {'Version': '0.75.0'}, 'Results': []})

    def test_selected_scanner_requires_independent_build_authority(self):
        contract = json.loads((ROOT / '.github/security/auxiliary-container-scope.json').read_text())
        self.assertEqual(EVIDENCE.METHOD, contract['scanner_independent_integrity'])
        self.assertTrue(contract['images']['scanner']['governed'])
        self.assertTrue(contract['images']['scanner']['candidate_build'])
        builder = contract['images']['scanner-builder']
        # Bind the retained runtime profile to its own reviewed manifest;
        # prospective source inputs do not qualify a replacement runtime.
        candidate = json.loads(EVIDENCE.CONTRACT.read_text())
        self.assertEqual(candidate['builder'], builder['reference'])
        self.assertEqual(candidate['builder_binary_sha256'], builder['identity']['sha256'])
        self.assertTrue(builder['governed'])
        self.assertEqual(['HIGH', 'CRITICAL'], builder['threshold'])

    def test_new_builder_reference_cannot_relabel_historical_compiler_receipts(self):
        contract = json.loads((ROOT / '.github/security/auxiliary-container-scope.json').read_text())
        candidate = json.loads(EVIDENCE.CONTRACT.read_text())
        candidate['sdk_sha256'] = '65efbc80fdc1fa2cd2631cad5b481777a68e8725f34e89f50fc6ac714e379b40'
        with self.assertRaisesRegex(ValueError, 'Unexpected scanner builder/compiler'):
            EVIDENCE.inventory(contract['images']['scanner'], candidate)


class TrivyRuntimeEnvironmentTest(unittest.TestCase):
    def test_reviewed_docker29_settings_are_accepted_in_either_order(self):
        reviewed = {'GOMEMLIMIT': '7GiB', 'GOMAXPROCS': '1'}
        for values in (['GOMEMLIMIT=7GiB', 'GOMAXPROCS=1', None],
                       ['GOMAXPROCS=1', 'GOMEMLIMIT=7GiB', None]):
            with self.subTest(values=values):
                BUILD.validate_runtime_environment(values, reviewed)

    def test_duplicate_keys_are_rejected_even_when_values_agree(self):
        reviewed = {'GOMEMLIMIT': '7GiB', 'GOMAXPROCS': '1'}
        for values in (['GOMEMLIMIT=7GiB', 'GOMEMLIMIT=7GiB', None],
                       ['GOMEMLIMIT=7GiB', 'GOMEMLIMIT=off', None],
                       ['GOMAXPROCS=1', 'GOMAXPROCS=1', None],
                       ['GOMAXPROCS=1', 'GOMAXPROCS=2', None]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                BUILD.validate_runtime_environment(values, reviewed)

    def test_missing_wrong_extra_and_malformed_settings_are_rejected(self):
        reviewed = {'GOMEMLIMIT': '7GiB', 'GOMAXPROCS': '1'}
        for values in (None, {}, (), [], [None], ['GOMEMLIMIT=7GiB', None],
                       ['GOMEMLIMIT=7GiB', 'GOMAXPROCS=1'],
                       [None, 'GOMEMLIMIT=7GiB', 'GOMAXPROCS=1'],
                       ['GOMEMLIMIT=off', 'GOMAXPROCS=1', None],
                       ['GOMEMLIMIT=7GiB', 'GOGC=off', None],
                       ['GOMEMLIMIT=7GiB', 'GODEBUG=x', None],
                       ['GOMEMLIMIT=7GiB', 'GOFLAGS=-tags=exclude', None],
                       ['GOMEMLIMIT=7GiB', 'PATH=/unreviewed', None],
                       ['GOMEMLIMIT=7GiB', 'GOMAXPROCS=1', 'GOGC=off', None],
                       ['GOMEMLIMIT=7GiB', None, None],
                       ['GOMEMLIMIT=7GiB', {'GOMAXPROCS': '1'}, None],
                       ['GOMEMLIMIT=7GiB', ' GOMAXPROCS=1', None],
                       ['GOMEMLIMIT=7GiB', 'GOMAXPROCS=1 ', None],
                       ['GOMEMLIMIT=7GiB', 'GOMAXPROCS', None],
                       ['GOMEMLIMIT=7GiB', 'GOMAXPROCS=1=2', None]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                BUILD.validate_runtime_environment(values, reviewed)

    def test_interim_contract_rejects_any_concurrency_override(self):
        reviewed = {'GOMEMLIMIT': '7GiB'}
        BUILD.validate_runtime_environment(['GOMEMLIMIT=7GiB', None], reviewed)
        for value in ('1', '2', '8'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                BUILD.validate_runtime_environment(['GOMEMLIMIT=7GiB', 'GOMAXPROCS=' + value, None], reviewed)


class TrivyTerminationTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        (self.directory / 'cache-analysis').mkdir()
        (self.directory / 'govulncheck').write_bytes(b'analyzer fixture')
        self.head, self.identifier = 'a' * 40, 'b' * 64
        self.name = 'enterprise-shop-trivy-analysis-' + 'c' * 32
        self.status, self.oom, self.completed = 0, False, False
        self.commands, self.observed = [], threading.Event()
        self.fail_collect, self.fail_cleanup, self.wrong_container = False, False, False
        self.analyzer = ['docker', 'run', '--rm', '--memory', '10g', '--cpus', '2', '--pids-limit', '512',
                         '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                         BUILD.BUILDER, '/evidence/govulncheck']
        for target, side in [(patch.object(BUILD, 'diagnostic_command'), self.probe),
                             (patch.object(BUILD.RYUK.ADVISORY, 'collect'), self.collect)]:
            mocked = target.start()
            self.addCleanup(target.stop)
            mocked.side_effect = side
        fixed = patch.object(BUILD.uuid, 'uuid4', return_value=SimpleNamespace(hex='c' * 32))
        fixed.start()
        self.addCleanup(fixed.stop)

    def probe(self, command):
        self.commands.append(command)
        if command[0] == 'inspect':
            self.observed.set()
            return json.dumps({'id': self.identifier, 'name': '/' + self.name, 'head':
                'd' * 40 if self.wrong_container else self.head, 'image': BUILD.BUILDER,
                'memory': 10 * 1024 ** 3, 'swap': 20 * 1024 ** 3, 'cpus': 2 * 10 ** 9,
                'pids': 512, 'readonly': True, 'runtime_env': ['GOMEMLIMIT=7GiB', None],
                'state': {'status': 'exited' if self.completed else 'running', 'exit': self.status,
                          'oom': self.oom, 'pid': 0, 'started': '', 'finished': ''}}).encode()
        if command[0] == 'events':
            return (json.dumps({'id': self.identifier, 'action': 'oom' if self.oom else 'die',
                               'time': 1, 'signal': '', 'exit': str(self.status)}) + '\n').encode()
        if self.fail_cleanup:
            raise subprocess.CalledProcessError(1, ['docker', 'rm'])
        self.assertEqual(['rm', '--force', self.identifier], command)
        return b''

    def collect(self, command, args, directory, mode, timeout):
        Path(command[7]).write_text(self.identifier)
        self.assertTrue(self.observed.wait(2))
        self.assertNotIn('--rm', command)
        self.assertEqual(BUILD.source_memory_command(self.analyzer)[3:], command[8:])
        self.assertEqual(['-mode=source', '-json', './cmd/trivy'], args)
        self.assertEqual(('source', 1800), (mode, timeout))
        self.completed = True
        if self.fail_collect:
            raise subprocess.TimeoutExpired('fixture', 1800)
        (directory / 'source-govulncheck.json').write_bytes(b'analysis fixture')
        (directory / 'source-govulncheck.log').write_bytes(b'')
        raw = json.dumps({'started_at': BUILD.RYUK.ADVISORY.utc_now(),
                          'completed_at': BUILD.RYUK.ADVISORY.utc_now()}).encode()
        (directory / 'source-go-acquisition.json').write_bytes(raw)
        return {'status': self.status, 'sha256': BUILD.sha(b'analysis fixture'), 'acquisition_sha256': BUILD.sha(raw)}

    def run_analysis(self):
        value = BUILD.source_analysis(self.analyzer, ['-mode=source', '-json', './cmd/trivy'],
                                      self.directory, self.head)
        self.receipt = {'analysis': {'source': value}, 'tool_sha256': BUILD.sha(b'analyzer fixture')}
        return value

    def validate(self):
        return BUILD.validate_source_diagnostics(self.directory, self.receipt, self.head)

    def save(self, report):
        raw = json.dumps(report).encode()
        (self.directory / 'source-termination.json').write_bytes(raw)
        self.receipt['analysis']['source']['diagnostics_sha256'] = BUILD.sha(raw)

    def test_success_preserves_analyzer_command_and_cleans_exact_owned_container(self):
        self.assertEqual(0, self.run_analysis()['status'])
        report = self.validate()
        self.assertTrue(report['cleanup'])
        self.assertFalse(report['container']['state']['oom'])
        self.assertIn(['rm', '--force', self.identifier], self.commands)

    def test_interim_memory_profile_preserves_default_source_concurrency(self):
        command = BUILD.source_memory_command(self.analyzer)
        self.assertEqual(self.analyzer[:-2] + ['-e', 'GOMEMLIMIT=7GiB'] + self.analyzer[-2:], command)
        self.assertEqual('7GiB', BUILD.SOURCE_GOMEMLIMIT)

    def test_runtime_overrides_and_changed_hard_limits_are_rejected(self):
        for extra in (['-e', 'GOMEMLIMIT=off'], ['--env', 'GOGC=off'], ['-e', 'GOMAXPROCS=8'],
                      ['-e', 'GODEBUG=x'], ['-e', 'GOFLAGS=-tags=exclude'],
                      ['--env=GOMEMLIMIT=off'], ['-eGOMEMLIMIT=off'], ['--env-file', '/tmp/env']):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, 'runtime override|environment option'):
                BUILD.source_memory_command(self.analyzer[:-2] + extra + self.analyzer[-2:])
        for flag, value in [('--memory', '20g'), ('--cpus', '4'), ('--pids-limit', '1024')]:
            command = self.analyzer.copy()
            command[command.index(flag) + 1] = value
            with self.assertRaisesRegex(ValueError, 'resource contract'):
                BUILD.source_memory_command(command)
        for extra in (['--memory=20g'], ['-m', '20g'], ['-m20g'], ['--cpus=4'], ['--pids-limit=1024']):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, 'resource contract'):
                BUILD.source_memory_command(self.analyzer[:-2] + extra + self.analyzer[-2:])

    def test_137_diagnostics_distinguish_oom_from_non_oom_without_changing_status(self):
        self.status = 137
        for oom in (True, False):
            with self.subTest(oom=oom):
                self.oom = oom
                self.assertEqual(137, self.run_analysis()['status'])
                report = self.validate()
                self.assertIs(report['container']['state']['oom'], oom)
                self.assertEqual('oom' if oom else 'die', report['events'][0]['action'])

    def test_timeout_removes_old_success_and_retains_cleanup_evidence(self):
        self.run_analysis()
        self.fail_collect = True
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_analysis()
        self.assertFalse((self.directory / 'source-go-acquisition.json').exists())
        report = json.loads((self.directory / 'source-termination.json').read_text())
        self.assertIsNone(report['analysis'])
        self.assertTrue(report['cleanup'])
        with self.assertRaises((ValueError, KeyError)):
            self.validate()

    def test_cleanup_failure_cannot_be_successful_diagnostic_evidence(self):
        self.fail_cleanup = True
        self.run_analysis()
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            self.validate()

    def test_oom_evidence_cannot_authorize_an_apparent_zero_exit(self):
        self.oom = True
        self.run_analysis()
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            self.validate()

    def test_unrelated_container_is_rejected_and_never_removed(self):
        self.wrong_container = True
        self.run_analysis()
        self.assertFalse(any(c[0] == 'rm' for c in self.commands))
        with self.assertRaises(KeyError):
            self.validate()

    def test_missing_malformed_oversized_and_tampered_evidence_is_rejected(self):
        self.run_analysis()
        path = self.directory / 'source-termination.json'
        original = path.read_bytes()
        for payload in (None, b'{', original + b' ', b' ' * (1024 * 1024 + 1)):
            with self.subTest(payload_size=None if payload is None else len(payload)):
                if payload is None:
                    path.unlink()
                else:
                    path.write_bytes(payload)
                with self.assertRaises((OSError, ValueError)):
                    self.validate()
        path.write_bytes(original)

    def test_rebound_stale_unrelated_or_incomplete_diagnostics_are_rejected(self):
        self.run_analysis()
        original = json.loads((self.directory / 'source-termination.json').read_text())
        for mutate in (lambda r: r.update(repository_head='d' * 40),
                       lambda r: r.update(completed_at='2026-01-01T00:00:00Z'),
                       lambda r: r['events'][0].update(id='d' * 64),
                       lambda r: r.update(samples=[]),
                       lambda r: r['samples'][0].update(cache={}),
                       lambda r: r['container'].update(memory=20 * 1024 ** 3),
                       lambda r: r['container'].update(runtime_env=['GOMEMLIMIT=off', None]),
                       lambda r: r['container'].update(runtime_env=['GOMEMLIMIT=7GiB', 'GOMEMLIMIT=7GiB', None]),
                       lambda r: r['container'].update(runtime_env=['GOMEMLIMIT=7GiB', 'GOMAXPROCS=1', None]),
                       lambda r: r['container'].update(runtime_env=['GOMEMLIMIT=7GiB', 'GOMAXPROCS=2', None]),
                       lambda r: r['container']['state'].update(exit=137),
                       lambda r: r.update(stdout_sha256='0' * 64)):
            report = copy.deepcopy(original)
            mutate(report)
            self.save(report)
            with self.assertRaises((ValueError, KeyError)):
                self.validate()


class TrivyActualImageIdentityTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.target = self.root / 'actual.tar'
        self.proof = self.root / 'identity.tar'
        self.fixture = ROOT / 'scripts/tests/fixtures/docker-identity/docker29-image.tar.gz'
        self.config_id = 'sha256:5069b87377ce91b47890d84793e8f68efe42e927f0b423fe958b7c428ef30379'
        self.descriptor_id = 'sha256:22a761becced308c3ef0e30f3a73ca236012b1f02a9109ddb2d2f418dd91a8ff'
        self.observed = {'Id': self.descriptor_id, 'Os': 'linux', 'Architecture': 'amd64', 'Size': 65536}
        self.corrupt = None
        self.commands = []

    def export(self, command, **kwargs):
        self.commands.append(command)
        output = Path(command[command.index('-o') + 1])
        if command[1] != 'save' or self.corrupt is None:
            output.write_bytes(self.fixture.read_bytes())
            return subprocess.CompletedProcess(command, 0)
        with tarfile.open(self.fixture) as source:
            files = {m.name: source.extractfile(m).read() for m in source if m.isfile()}
        name = ('blobs/sha256/' + self.config_id.split(':')[1] if self.corrupt == 'config'
                else json.loads(files['manifest.json'])[0]['Layers'][0])
        files[name] += b'changed'
        with tarfile.open(output, 'w') as saved:
            for path, data in files.items():
                member = tarfile.TarInfo(path)
                member.size = len(data)
                saved.addfile(member, io.BytesIO(data))
        return subprocess.CompletedProcess(command, 0)

    def collect(self):
        with patch.object(COMPAT.subprocess, 'check_output', return_value=json.dumps([self.observed]).encode()), \
                patch.object(COMPAT.subprocess, 'run', side_effect=self.export):
            return COMPAT.export_actual_image('mutable:tag', self.target, self.proof)

    def test_docker29_descriptor_is_bound_to_original_configuration_and_scan_archive(self):
        config, identity = self.collect()
        self.assertEqual(self.config_id, config)
        self.assertNotEqual(self.descriptor_id, config)
        self.assertEqual({'docker_id': self.descriptor_id, 'proof': 'identity.tar'}, identity)
        self.assertEqual(config, EVIDENCE.BINARY.configuration_evidence(self.proof, self.descriptor_id))
        exports = [c for c in self.commands if c[1] == 'save']
        self.assertEqual(1, len(exports))
        self.assertEqual(self.descriptor_id, exports[0][-1])
        self.assertNotIn('mutable:tag', exports[0])

    def test_classic_configuration_identity_remains_accepted(self):
        self.observed['Id'] = self.config_id
        config, identity = self.collect()
        self.assertEqual(self.config_id, config)
        self.assertEqual(self.config_id, identity['docker_id'])

    def test_unrelated_descriptor_cannot_authorize_the_archive(self):
        self.observed['Id'] = 'sha256:' + '0' * 64
        with self.assertRaisesRegex(ValueError, 'inspected immutable image'):
            self.collect()
        self.assertFalse(self.target.exists())

    def test_changed_configuration_or_layer_in_actual_scan_export_is_rejected(self):
        for corruption in ('config', 'layer'):
            self.corrupt = corruption
            with self.subTest(corruption=corruption), self.assertRaises((ValueError, OSError)):
                self.collect()

    def test_retained_metadata_cannot_authorize_a_different_descriptor(self):
        self.collect()
        with self.assertRaisesRegex(ValueError, 'inspected immutable image'):
            EVIDENCE.BINARY.configuration_evidence(self.proof, 'sha256:' + '0' * 64)


class TrivyCompatibilityStorageTest(unittest.TestCase):
    # Exact blocking findings from the pinned reference executable in CI #1453, attempt 10.
    REFERENCE_FINDINGS = {
        ('CVE-2026-111943', 'stdlib', 'v1.27.1', 'HIGH'),
        ('CVE-2026-116587', 'github.com/go-jose/go-jose/v4', 'v4.1.5', 'HIGH'),
        ('CVE-2026-116591', 'github.com/klauspost/compress', 'v1.20.0', 'HIGH'),
        ('CVE-2026-78661', 'golang.org/x/net', 'v0.59.0', 'HIGH'),
        ('CVE-2026-78667', 'stdlib', 'v1.27.1', 'HIGH'),
        ('CVE-2026-78669', 'golang.org/x/net', 'v0.59.0', 'HIGH'),
        ('CVE-2026-78669', 'stdlib', 'v1.27.1', 'HIGH'),
        ('CVE-2026-95839', 'github.com/containerd/containerd/v2', 'v2.4.1', 'HIGH'),
        ('CVE-2026-97031', 'stdlib', 'v1.27.1', 'HIGH'),
        ('CVE-2026-97044', 'golang.org/x/net', 'v0.59.0', 'HIGH'),
        ('CVE-2026-97044', 'stdlib', 'v1.27.1', 'HIGH'),
        ('CVE-2026-97047', 'golang.org/x/net', 'v0.59.0', 'HIGH'),
        ('CVE-2026-97047', 'stdlib', 'v1.27.1', 'HIGH'),
        ('CVE-2026-97048', 'stdlib', 'v1.27.1', 'HIGH'),
        ('CVE-2026-97049', 'stdlib', 'v1.27.1', 'HIGH'),
        ('CVE-2026-97050', 'stdlib', 'v1.27.1', 'HIGH'),
        ('CVE-2026-97053', 'stdlib', 'v1.27.1', 'HIGH'),
    }

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.build = self.root / 'build'
        self.build.mkdir()
        self.candidate = b'candidate fixture'
        self.reference = b'reference fixture'
        self.reference_findings = self.REFERENCE_FINDINGS.copy()
        self.candidate_findings = {}
        self.candidate_purl = 'pkg:generic/fixture@1'
        self.failure = None
        self.commands = []
        self.runs = []
        self.head = TrivyArtifactHandoffTest.HEAD
        self.producer_time = datetime.fromisoformat('2026-12-01T15:28:00Z')
        self.database_metadata = ArchivedTrivyDatabaseTest.METADATA.copy()
        clock = self.enterContext(patch.object(COMPAT.EVIDENCE, 'datetime', wraps=datetime))
        clock.now.side_effect = lambda _: self.producer_time
        source = self.root / 'source'
        source.mkdir()
        archive = BUILD.image_archive(self.candidate, b'CA', source)[4]
        self.actual_image = BUILD.image_archive(b'actual fixture', b'CA', source)
        (self.build / 'image.tar').write_bytes(archive)
        COMPAT.write(self.build / 'build-receipt.json', {'image_reference': 'local/candidate:fixture',
            'binary_sha256': COMPAT.sha(self.candidate), 'repeat_sha256': COMPAT.sha(self.candidate),
            'go_version': BUILD.GO_VERSION, 'repository_head': self.head})
        for target, replacement in ((patch.object(COMPAT.subprocess, 'run'), self.run_command),
                                    (patch.object(COMPAT.subprocess, 'check_output'), self.output),
                                    (patch.object(COMPAT, 'REFERENCE_BINARY', COMPAT.sha(self.reference)), None),
                                    (patch.object(COMPAT.shutil, 'disk_usage'), (20 * 1024 ** 3,) * 3)):
            mocked = target.start()
            self.addCleanup(target.stop)
            if callable(replacement):
                mocked.side_effect = replacement
            elif isinstance(replacement, tuple):
                mocked.return_value = COMPAT.shutil._ntuple_diskusage(*replacement)

    def output(self, command, **kwargs):
        if command[0] == 'git':
            return self.head
        if command[1] == 'create':
            return 'fixture-container'
        return json.dumps([{'Id': self.actual_image[1], 'Os': 'linux', 'Architecture': 'amd64',
                            'Size': len(self.actual_image[3])}]).encode()

    def run_command(self, command, **kwargs):
        self.commands.append(command)
        if command[1] == 'cp':
            Path(command[-1]).write_bytes(self.reference)
        elif command[1] == 'save' or command[1:3] == ['image', 'save']:
            Path(command[command.index('-o') + 1]).write_bytes(self.actual_image[4])
        elif command[1] == 'run':
            self.runs.append(command)
            mounts = {value.split(':')[1]: Path(value.split(':')[0])
                      for index, value in enumerate(command) if index and command[index - 1] == '-v'}
            if '--download-db-only' in command:
                for name in ('/tmp', '/cache'):
                    self.assertEqual([], list(mounts[name].iterdir()))
                    self.assertEqual(os.getuid(), mounts[name].stat().st_uid)
                    self.assertEqual(os.getgid(), mounts[name].stat().st_gid)
                    self.assertEqual(0o700, mounts[name].stat().st_mode & 0o777)
                (mounts['/tmp'] / 'partial').write_bytes(b'staging')
                if self.failure:
                    kwargs['stdout'].write('no space left on device\n')
                    raise subprocess.CalledProcessError(1, command)
                db = mounts['/cache'] / 'db'
                db.mkdir()
                (db / 'trivy.db').write_bytes(b'fresh database')
                COMPAT.write(db / 'metadata.json', self.database_metadata)
            elif '--download-java-db-only' in command:
                pass
            elif '--output' in command:
                output = mounts['/evidence'] / Path(command[command.index('--output') + 1]).name
                purl = self.candidate_purl if 'local/candidate:fixture' in command else 'pkg:generic/fixture@1'
                if 'convert' in command:
                    COMPAT.write(output, {'bomFormat': 'CycloneDX', 'specVersion': '1.7',
                        'components': [{'purl': purl}]})
                else:
                    name = output.name.removesuffix('.raw.json')
                    findings = self.reference_findings if name == 'reference-rootfs' else (
                        {('CVE-2025-48734', 'commons-beanutils:commons-beanutils', '1.9.4', 'HIGH')}
                        if name == 'vulnerable' else self.candidate_findings.get(name, set()))
                    COMPAT.write(output, {'SchemaVersion': 2, 'Trivy': {'Version': '0.75.0'},
                        'Metadata': {'ImageID': self.actual_image[1]}, 'Results': [{
                            'Packages': [{'Identifier': {'PURL': purl}}],
                            'Vulnerabilities': [dict(zip(('VulnerabilityID', 'PkgName', 'InstalledVersion', 'Severity'), v))
                                                for v in findings]}]})
            else:
                return subprocess.CompletedProcess(command, 1)
        return subprocess.CompletedProcess(command, 0)

    def archived_download(self, attempt):
        downloads = self.root / f'downloads-{attempt}'
        collection = downloads / f'trivy-candidate-collection-attempt-{attempt}'
        compatibility = collection / 'trivy-compatibility'
        collection.mkdir(parents=True)
        result = COMPAT.collect(self.build, compatibility)
        # The command fixture substitutes bytes for the upstream scanner. Keep the pinned
        # reference identity in the receipt that exercises the real compatibility reader.
        result['byte_inputs']['reference-rootfs/trivy'] = REFERENCE_BINARY
        COMPAT.write(compatibility / 'result.json', result)
        candidate = {'image_reference': result['candidate'], 'image_id': 'sha256:fixture',
                     'binary_sha256': COMPAT.sha(self.candidate),
                     'archive_sha256': COMPAT.sha((self.build / 'image.tar').read_bytes())}
        (collection / 'container-security/auxiliary/scanner-provenance').mkdir(parents=True)
        build = collection / 'trivy-candidate'
        build.mkdir()
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode='w:gz') as payload:
            for name, data in {'image.tar': (self.build / 'image.tar').read_bytes(),
                               'trivy.repeat': self.candidate, 'govulncheck': b'analyzer fixture',
                               'upstream.tar.gz': b'upstream fixture', 'sdk.tar.gz': b'sdk fixture'}.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                payload.addfile(member, io.BytesIO(data))
        payload = archive.getvalue()
        width = (len(payload) + 9) // 10
        chunks = {}
        for index in range(10):
            slot = f'{index:02d}'
            chunk = downloads / f'trivy-candidate-payload-{slot}-attempt-{attempt}' / slot
            chunk.parent.mkdir()
            part = payload[index * width:(index + 1) * width]
            chunk.write_bytes(part)
            chunks[slot] = COMPAT.sha(part)
        COMPAT.write(build / 'transport.json', {'payload_sha256': COMPAT.sha(payload), 'chunks': chunks})
        return downloads, collection, candidate

    def replay_download(self, downloads, candidate, attempt, now, expected_chunks=10):
        # Exercise the real transport and compatibility checks without rebuilding Go or loading Docker.
        checkout = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.root)))
        contract = checkout / 'candidate.json'
        COMPAT.write(contract, candidate)
        with (patch.object(LOAD, 'ROOT', checkout),
              patch.object(LOAD.EVIDENCE, 'CONTRACT', contract),
              patch.object(LOAD.EVIDENCE, 'datetime', wraps=datetime) as clock,
              patch.object(LOAD.EVIDENCE.BUILD, 'prepare'),
              patch.object(LOAD.EVIDENCE, 'validate_build'),
              patch.object(LOAD.EVIDENCE, 'validate_upstream'),
              patch.object(LOAD.EVIDENCE.BINARY, 'inspect_configuration'),
              patch.object(LOAD.subprocess, 'run') as docker):
            clock.now.return_value = now
            try:
                LOAD.load(downloads, checkout.with_name(checkout.name + '-runtime'), attempt, expected_chunks)
            except Exception:
                docker.assert_not_called()
                raise
            docker.assert_called_once()

    def test_delayed_consumer_retry_rejects_coherent_archived_evidence_and_recovers_with_fresh_producer(self):
        downloads, _, candidate = self.archived_download(1)
        self.replay_download(downloads, candidate, 1, self.producer_time)
        self.replay_download(downloads, candidate, 1, ArchivedTrivyDatabaseTest.DEADLINE - timedelta(seconds=1))
        for now in (ArchivedTrivyDatabaseTest.DEADLINE, ArchivedTrivyDatabaseTest.RETRY_TIME):
            with self.subTest(now=now), self.assertRaisesRegex(ValueError,
                    f'Expired vulnerability database .* from producer attempt 1.*{self.head}.*'
                    'rerun trivy-candidate with its dependents'):
                self.replay_download(downloads, candidate, 1, now)
        self.producer_time = ArchivedTrivyDatabaseTest.RETRY_TIME
        self.database_metadata = {'Version': 2, 'UpdatedAt': self.producer_time.isoformat(),
            'DownloadedAt': self.producer_time.isoformat(), 'NextUpdate': (self.producer_time + timedelta(days=1)).isoformat()}
        fresh, _, candidate = self.archived_download(5)
        self.replay_download(fresh, candidate, 5, self.producer_time)

    def test_partial_mixed_or_unexpected_download_set_is_rejected(self):
        downloads, _, candidate = self.archived_download(1)
        chunk = downloads / 'trivy-candidate-payload-09-attempt-1'
        mixed = chunk.with_name(chunk.name.replace('attempt-1', 'attempt-2'))
        chunk.rename(mixed)
        with self.assertRaisesRegex(ValueError, 'Trivy artifact directories'):
            self.replay_download(downloads, candidate, 1, self.producer_time)
        mixed.rename(chunk)
        extra = downloads / 'trivy-candidate-payload-10-attempt-1'
        extra.mkdir()
        with self.assertRaisesRegex(ValueError, 'Trivy artifact directories'):
            self.replay_download(downloads, candidate, 1, self.producer_time)
        with self.assertRaisesRegex(ValueError, 'IDs do not match the transport manifest'):
            self.replay_download(downloads, candidate, 1, self.producer_time, expected_chunks=11)

    def test_corrupted_chunk_payload_and_incompatible_head_fail_before_loading(self):
        downloads, collection, candidate = self.archived_download(1)
        chunk = downloads / 'trivy-candidate-payload-00-attempt-1/00'
        saved = chunk.read_bytes()
        chunk.write_bytes(saved + b'changed')
        with self.assertRaisesRegex(ValueError, 'transport chunk drift'):
            self.replay_download(downloads, candidate, 1, self.producer_time)
        chunk.write_bytes(saved)
        transport = collection / 'trivy-candidate/transport.json'
        original = COMPAT.read(transport)
        COMPAT.write(transport, original | {'payload_sha256': 'wrong'})
        with self.assertRaisesRegex(ValueError, 'transport payload drift'):
            self.replay_download(downloads, candidate, 1, self.producer_time)
        COMPAT.write(transport, original)
        receipt = collection / 'trivy-compatibility/result.json'
        original_receipt = COMPAT.read(receipt)
        COMPAT.write(receipt, original_receipt | {'repository_head': 'different-head'})
        with self.assertRaisesRegex(ValueError, 'wrong scanner command evidence'):
            self.replay_download(downloads, candidate, 1, self.producer_time)
        COMPAT.write(receipt, original_receipt | {'database': {'Version': 1}})
        with self.assertRaisesRegex(ValueError, 'database metadata differs'):
            self.replay_download(downloads, candidate, 1, ArchivedTrivyDatabaseTest.RETRY_TIME)

    def assert_cleaned(self, directory):
        for name in ('inputs', 'cache', 'temporary'):
            self.assertFalse((directory / name).exists())

    def test_both_paths_use_private_disk_with_unchanged_container_boundaries(self):
        for images in ([], ['local/actual:fixture']):
            with self.subTest(images=images):
                self.runs.clear()
                directory = self.root / ('actual' if images else 'reference')
                self.assertTrue(COMPAT.collect(self.build, directory, images)['verified'])
                storage = COMPAT.read(directory / 'scratch-storage.json')
                self.assertEqual((8 if images else 2) * 1024 ** 3, storage['minimum_free_bytes'])
                for command in self.runs:
                    self.assertNotIn('--tmpfs', command)
                    self.assertIn(f'{directory}/temporary:/tmp', command)
                    self.assertIn(f'{directory}/inputs:/input:ro', command)
                    mounts = {value.split(':')[1]: value.split(':')[0]
                              for index, value in enumerate(command) if index and command[index - 1] == '-v'}
                    self.assertEqual({'/tmp', '/input', '/cache', '/evidence'}, set(mounts))
                    self.assertIn(mounts['/cache'], {str(directory / 'cache'),
                        str(directory / 'reference/empty-cache'), str(directory / 'candidate/empty-cache')})
                    for option, value in (('--user', f'{os.getuid()}:{os.getgid()}'), ('--cap-drop', 'ALL'),
                                          ('--security-opt', 'no-new-privileges'), ('--pids-limit', '128'),
                                          ('--memory', '4g'), ('--cpus', '2')):
                        self.assertEqual(value, command[command.index(option) + 1])
                    self.assertIn('--read-only', command)
                    self.assertNotIn('/var/run/docker.sock', ' '.join(command))
                    if '--download-db-only' not in command and '--download-java-db-only' not in command:
                        self.assertEqual('none', command[command.index('--network') + 1])
                self.assert_cleaned(directory)

    def test_low_capacity_blocks_before_database_execution_and_cleans_private_state(self):
        for images in ([], ['local/actual:fixture']):
            directory = self.root / ('low-actual' if images else 'low-reference')
            with patch.object(COMPAT.shutil, 'disk_usage', return_value=COMPAT.shutil._ntuple_diskusage(1, 1, 0)):
                with self.assertRaisesRegex(ValueError, 'Insufficient.*free runner disk space'):
                    COMPAT.collect(self.build, directory, images)
            self.assertFalse(self.runs)
            self.assertFalse((directory / 'result.json').exists())
            self.assertTrue((directory / 'scratch-storage.json').exists())
            self.assert_cleaned(directory)

    def test_previous_reference_finding_set_is_rejected(self):
        reclassified = {'CVE-2026-97044', 'CVE-2026-97047', 'CVE-2026-97048',
                        'CVE-2026-97049', 'CVE-2026-97050', 'CVE-2026-97053'}
        self.reference_findings = {
            (advisory, package, version, 'UNKNOWN' if advisory in reclassified else severity)
            for advisory, package, version, severity in self.reference_findings
        }
        with self.assertRaisesRegex(ValueError, 'differs from the reviewed blocking findings'):
            COMPAT.collect(self.build, self.root / 'previous-reference-set')

    def test_december_17_reference_findings_require_the_reconciled_expected_set(self):
        reclassified = ('CVE-2026-97050', 'stdlib', 'v1.27.1', 'HIGH')
        previous_expected = self.REFERENCE_FINDINGS - {reclassified}
        directory = self.root / 'previous-expected'
        with patch.object(COMPAT, 'EXPECTED', previous_expected):
            with self.assertRaisesRegex(ValueError, 'differs from the reviewed blocking findings'):
                COMPAT.collect(self.build, directory)
        self.assertFalse((directory / 'result.json').exists())

        result = COMPAT.collect(self.build, self.root / 'reconciled-expected')
        self.assertTrue(result['verified'])
        self.assertEqual(self.REFERENCE_FINDINGS,
                         set(map(tuple, result['outputs']['reference']['cases']['reference-rootfs']['blocked'])))

    def test_unreviewed_reference_finding_is_rejected_even_at_the_expected_count(self):
        unexpected = ('CVE-2026-00000', 'example/module', 'v1.0.0', 'HIGH')
        removed_finding = ('CVE-2026-95839', 'github.com/containerd/containerd/v2', 'v2.4.1', 'HIGH')
        for label, removed in [('additional', set()), ('replacement', {removed_finding})]:
            with self.subTest(label=label):
                self.reference_findings = (self.REFERENCE_FINDINGS - removed) | {unexpected}
                with self.assertRaisesRegex(ValueError, 'differs from the reviewed blocking findings'):
                    COMPAT.collect(self.build, self.root / label)

    def test_candidate_rootfs_and_image_still_reject_blocking_findings(self):
        for name, severity in [('candidate-rootfs', 'HIGH'), ('candidate-image', 'CRITICAL')]:
            with self.subTest(name=name, severity=severity):
                self.candidate_findings = {name: {('CVE-2026-00000', 'example/module', 'v1.0.0', severity)}}
                with self.assertRaisesRegex(ValueError, 'Actual candidate still has HIGH/CRITICAL findings'):
                    COMPAT.collect(self.build, self.root / name)

    def test_scanners_must_agree_even_when_each_raw_report_matches_its_sbom(self):
        self.candidate_purl = 'pkg:generic/fixture@2'
        with self.assertRaisesRegex(ValueError, 'Scanner behavior/package/advisory disagreement'):
            COMPAT.collect(self.build, self.root / 'package-disagreement')

    def test_download_exhaustion_is_secret_free_and_the_next_run_has_fresh_state(self):
        directory = self.root / 'failed'
        self.failure = True
        with patch.dict(os.environ, {'TRIVY_DB_REPOSITORY': 'https://registry.invalid/db?token=secret-fixture'}):
            with self.assertRaisesRegex(ValueError, 'database-update.log.*free runner disk space') as failure:
                COMPAT.collect(self.build, directory)
        self.assertNotIn('secret-fixture', str(failure.exception))
        self.assertFalse((directory / 'result.json').exists())
        self.assertIn('no space left', (directory / 'database-update.log').read_text())
        self.assert_cleaned(directory)
        self.failure = False
        self.assertTrue(COMPAT.collect(self.build, self.root / 'fresh')['verified'])

    def test_existing_directory_is_rejected_without_deleting_another_runs_data(self):
        directory = self.root / 'existing'
        directory.mkdir()
        marker = directory / 'temporary'
        marker.mkdir()
        (marker / 'other-run').write_text('keep')
        with self.assertRaisesRegex(ValueError, 'already exists'):
            COMPAT.collect(self.build, directory)
        self.assertEqual('keep', (marker / 'other-run').read_text())
        self.assertFalse(self.commands)

    def test_early_invalid_build_cleans_inputs_without_emitting_success(self):
        (self.build / 'image.tar').write_bytes(b'malformed archive')
        directory = self.root / 'invalid'
        with self.assertRaises(tarfile.ReadError):
            COMPAT.collect(self.build, directory)
        self.assert_cleaned(directory)
        self.assertFalse((directory / 'result.json').exists())

    def test_uploaded_evidence_excludes_private_storage_in_both_paths(self):
        workflow = (ROOT / '.github/workflows/ci.yml').read_text()
        for directory in ('trivy-compatibility', 'trivy-actual-compatibility'):
            for name in ('inputs', 'cache', 'temporary'):
                self.assertIn(f'!.tmp/{directory}/{name}/**', workflow)


class TrivyTrustContractTest(unittest.TestCase):
    def setUp(self):
        self.candidate = {'image_id': 'sha256:' + 'a' * 64,
            'image_reference': 'local/enterprise-shop-trivy:sha256-' + 'a' * 64,
            'binary_sha256': 'b' * 64, 'repeat_sha256': 'b' * 64, 'go_version': BUILD.GO_VERSION,
            'observed_module_notices': [],
            'exceptions': [], 'applicability': [], 'builder': BUILD.BUILDER,
            'builder_image_id': BUILD.BUILDER_ID, 'builder_manifest': BUILD.BUILDER_MANIFEST,
            'builder_binary_sha256': BUILD.BUILDER_BINARY, 'sdk_sha256': BUILD.SDK_SHA, 'sdk_tools': BUILD.SDK_TOOLS,
            'upstream_source_sha': BUILD.SOURCE, 'upstream_archive_sha256': BUILD.ARCHIVE_SHA,
            'patch_sha256': BUILD.PATCH_SHA, 'go_mod_sha256': BUILD.GO_MOD_SHA, 'go_sum_sha256': BUILD.GO_SUM_SHA,
            'flags': BUILD.FLAGS, 'upx': False, 'independent_cold_caches': True,
            'buildinfo': {'go_version': BUILD.GO_VERSION, 'path': 'github.com/aquasecurity/trivy/cmd/trivy',
                'main_module': 'github.com/aquasecurity/trivy', 'main_version': '(devel)',
                'dependencies': {'golang.org/x/net': {'version': 'v0.64.0',
                    'sum': 'h1:53ifrhEzp+ONK30skBCpjs0ucZyn/eIpWUhqQQjrFNM='},
                    'github.com/go-jose/go-jose/v4': {'version': 'v4.1.6',
                    'sum': 'h1:sNRkftxFJxwsILiQukqp5z83QBSmntVwmgRY7AqBDO4='}},
                'build': {'CGO_ENABLED': '0', 'GOARCH': 'amd64', 'GOOS': 'linux', 'GOAMD64': 'v1',
                          '-buildmode': 'exe', '-trimpath': 'true'}}}
        self.image = {'reference': self.candidate['image_reference'], 'go_version': BUILD.GO_VERSION,
                      'identity': {'sha256': self.candidate['binary_sha256']}, 'exceptions': [], 'applicability': []}

    def validate(self):
        EVIDENCE.inventory(self.image, self.candidate)

    def test_reviewed_source_compiler_and_module_identities_are_accepted(self):
        self.validate()

    def test_known_vulnerable_official_executable_cannot_be_selected(self):
        self.candidate['binary_sha256'] = self.candidate['repeat_sha256'] = COMPAT.REFERENCE_BINARY
        self.image['identity']['sha256'] = COMPAT.REFERENCE_BINARY
        with self.assertRaisesRegex(ValueError, 'vulnerable'):
            self.validate()

    def test_vulnerable_compiler_or_net_module_is_rejected(self):
        for mutate in (lambda v: v['buildinfo'].update(go_version='1.27.1'),
                       lambda v: v['buildinfo'].update(go_version='1.27.2'),
                       lambda v: v['buildinfo'].update(go_version='1.27.3'),
                       lambda v: v['buildinfo'].update(go_version='1.27.4'),
                       lambda v: v['buildinfo']['dependencies']['golang.org/x/net'].update(version='v0.59.0'),
                       lambda v: v['buildinfo']['dependencies']['golang.org/x/net'].update(version='v0.60.0'),
                       lambda v: v['buildinfo']['dependencies']['golang.org/x/net'].update(version='v0.61.0'),
                       lambda v: v['buildinfo']['dependencies']['golang.org/x/net'].update(version='v0.62.0'),
                       lambda v: v['buildinfo']['dependencies']['golang.org/x/net'].update(
                           sum='h1:79p50tfZlm0J9YfoDsSi639qSXNGVwEzOPLCxM2FsYU=')):
            old = copy.deepcopy(self.candidate)
            mutate(self.candidate)
            with self.assertRaisesRegex(ValueError, 'vulnerable'):
                self.validate()
            self.candidate = old

    def test_vulnerable_go_jose_or_unverified_module_sum_is_rejected(self):
        for values in ({'version': 'v4.1.5'}, {'sum': 'h1:unverified'}):
            old = copy.deepcopy(self.candidate)
            self.candidate['buildinfo']['dependencies']['github.com/go-jose/go-jose/v4'].update(values)
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, 'vulnerable'):
                self.validate()
            self.candidate = old

    def test_raw_inventory_requires_the_patched_actual_standard_library(self):
        metadata = self.candidate['buildinfo']
        report = {'Results': [{'Target': 'usr/local/bin/trivy', 'Type': 'gobinary',
            'Packages': [{'Name': name, 'Version': version} for name, version in
                [(metadata['main_module'], ''), ('stdlib', 'v' + BUILD.GO_VERSION), ('golang.org/x/net', 'v0.64.0'),
                 ('github.com/go-jose/go-jose/v4', 'v4.1.6')]]}]}
        proof = {'image_id': self.candidate['image_id'], 'resolved_digest': self.candidate['image_id'],
                 'identity_authority': 'local-configuration-and-archive'}
        with tempfile.TemporaryDirectory() as temporary:
            contract = Path(temporary) / 'candidate.json'
            contract.write_text(json.dumps(self.candidate))
            with patch.object(EVIDENCE, 'CONTRACT', contract), patch.object(EVIDENCE, 'validate_build',
                    return_value=(metadata, {}, {})):
                EVIDENCE.validate(self.image, proof, report, Path(temporary), 'fixture-head')
                report['Results'][0]['Packages'][1]['Version'] = 'v1.27.2'
                with self.assertRaisesRegex(ValueError, 'package readback'):
                    EVIDENCE.validate(self.image, proof, report, Path(temporary), 'fixture-head')

    def test_source_patch_and_go_manifests_cannot_drift(self):
        for key in ('upstream_source_sha', 'upstream_archive_sha256', 'patch_sha256', 'go_mod_sha256', 'go_sum_sha256'):
            with self.subTest(key=key):
                old = self.candidate[key]
                self.candidate[key] = 'changed'
                with self.assertRaisesRegex(ValueError, 'source'):
                    self.validate()
                self.candidate[key] = old

    def test_unexpected_builder_or_compiler_bytes_are_rejected(self):
        for key in ('builder', 'builder_image_id', 'builder_manifest', 'builder_binary_sha256', 'sdk_sha256'):
            with self.subTest(key=key):
                old = self.candidate[key]
                self.candidate[key] = 'changed'
                with self.assertRaisesRegex(ValueError, 'compiler'):
                    self.validate()
                self.candidate[key] = old

    def test_nonreproducible_executable_is_rejected(self):
        self.candidate['repeat_sha256'] = 'c' * 64
        with self.assertRaisesRegex(ValueError, 'nonreproducible'):
            self.validate()

    def test_same_compiler_cache_cannot_be_reported_as_independent_builds(self):
        self.candidate['independent_cold_caches'] = False
        with self.assertRaisesRegex(ValueError, 'settings'):
            self.validate()

    def test_legacy_docker_module_in_actual_binary_cannot_be_waived(self):
        self.candidate['buildinfo']['dependencies']['github.com/docker/docker'] = {'version': 'v28.5.2+incompatible', 'sum': 'h1:fixture'}
        with self.assertRaisesRegex(ValueError, 'Legacy Docker'):
            self.validate()

    def test_scanner_advisory_exceptions_are_rejected(self):
        self.candidate['exceptions'] = ['CVE-2026-78669']
        with self.assertRaisesRegex(ValueError, 'exception'):
            self.validate()

    def test_scanner_applicability_waiver_is_rejected(self):
        self.candidate['applicability'] = ['GO-2026-5932']
        with self.assertRaisesRegex(ValueError, 'waiver'):
            self.validate()


class IndependentTrivyAnalysisTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.metadata = {'path': 'github.com/aquasecurity/trivy/cmd/trivy',
                         'main_module': 'github.com/aquasecurity/trivy',
                         'dependencies': {'golang.org/x/net': {'version': 'v0.62.0'},
                                          'golang.org/x/crypto': {'version': 'v0.58.0'}}}
        self.packages = [{'ImportPath': 'net/http'}, {'ImportPath': 'golang.org/x/net/http2',
                         'Module': {'Path': 'golang.org/x/net'}}]
        functions = sorted(['net/http.F' + str(i) for i in range(10001)])
        self.symbols = {'binary_sha256': 'b' * 64, 'reader_go_version': 'go' + BUILD.GO_VERSION,
                        'function_count': len(functions), 'functions': functions}
        self.candidate = {'binary_sha256': 'b' * 64, 'observed_module_notices': ['GO-2026-5932'],
                          'binary_functions': {'count': len(functions), 'names_sha256':
                              EVIDENCE.sha(json.dumps(functions, separators=(',', ':')).encode())}}
        self.streams = {}
        self.receipt = {'analysis': {}}
        self.acquired_at = NOW
        clock_patch = patch.object(EVIDENCE.BUILD.RYUK.ADVISORY, 'datetime', wraps=datetime)
        clock = clock_patch.start()
        self.addCleanup(clock_patch.stop)
        clock.now.return_value = NOW
        for mode in ('source', 'binary'):
            self.streams[mode] = [
                {'config': {'scan_mode': mode, 'scan_level': 'symbol', 'scanner_name': 'govulncheck',
                            'scanner_version': BUILD.TOOL, 'db': 'https://vuln.go.dev',
                            'db_last_modified': MODIFIED}},
                {'SBOM': {'go_version': 'go' + BUILD.GO_VERSION,
                          'roots': [self.metadata['path' if mode == 'source' else 'main_module']],
                          'modules': [{'path': name, 'version': identity['version']}
                                      for name, identity in self.metadata['dependencies'].items()]}},
                {'osv': {'id': 'GO-2026-5932', 'affected': [{'package': {'name': 'golang.org/x/crypto'},
                         'ecosystem_specific': {'imports': [{'path': 'golang.org/x/crypto/openpgp'}]}}]}},
                {'finding': {'osv': 'GO-2026-5932',
                             'trace': [{'module': 'golang.org/x/crypto', 'version': 'v0.58.0'}]}}]

    def validate(self):
        (self.directory / 'binary-symbols.json').write_text(json.dumps(self.symbols))
        for mode, stream in self.streams.items():
            data = ''.join(json.dumps(m) + '\n' for m in stream).encode()
            (self.directory / (mode + '-govulncheck.json')).write_bytes(data)
            status = self.receipt['analysis'].get(mode, {}).get('status', 0)
            self.receipt['analysis'][mode] = fixture(self.directory, mode, now=self.acquired_at)
            self.receipt['analysis'][mode]['status'] = status
        return EVIDENCE.advisory_analysis(self.candidate, self.receipt, self.directory, self.metadata, self.packages)

    def test_module_notice_remains_visible_only_when_all_affected_code_is_absent(self):
        result = self.validate()
        self.assertEqual(['GO-2026-5932'], result['source']['module_notices'])
        self.assertEqual(0, result['binary']['callable_findings'])

    def test_advisory_service_error_cannot_be_zero_findings(self):
        for status in (2, 137):
            self.receipt['analysis']['source'] = {'status': status, 'diagnostics_sha256': '0' * 64}
            with self.assertRaisesRegex(ValueError, 'failed independent'):
                self.validate()

    def test_self_scan_cannot_substitute_for_independent_authority(self):
        self.streams['binary'][0]['config']['scanner_name'] = 'trivy'
        with self.assertRaisesRegex(ValueError, 'authority'):
            self.validate()

    def test_stale_acquisition_cannot_be_clean(self):
        self.acquired_at = NOW - timedelta(days=3)
        with self.assertRaisesRegex(ValueError, 'Stale'):
            self.validate()

    def test_future_advisory_metadata_is_rejected(self):
        self.streams['source'][0]['config']['db_last_modified'] = '2099-01-01T00:00:00Z'
        with self.assertRaisesRegex(ValueError, 'Future/contradictory'):
            self.validate()

    def test_complete_compiled_module_inventory_is_required(self):
        self.streams['binary'][1]['SBOM']['modules'] = []
        with self.assertRaisesRegex(ValueError, 'omitted compiled'):
            self.validate()

    def test_incomplete_function_readback_is_rejected(self):
        self.symbols['functions'].pop()
        self.symbols['function_count'] -= 1
        with self.assertRaisesRegex(ValueError, 'function readback|function census'):
            self.validate()

    def test_actual_callable_finding_is_rejected(self):
        self.streams['binary'][-1]['finding']['trace'][0].update(package='golang.org/x/crypto/openpgp', function='ReadMessage')
        with self.assertRaisesRegex(ValueError, 'callable'):
            self.validate()

    def test_affected_compiled_package_cannot_borrow_module_only_notice(self):
        self.packages.append({'ImportPath': 'golang.org/x/crypto/openpgp', 'Module': {'Path': 'golang.org/x/crypto'}})
        with self.assertRaisesRegex(ValueError, 'compiled scanner'):
            self.validate()

    def test_affected_executable_function_cannot_borrow_module_only_notice(self):
        functions = self.symbols['functions']
        functions.append('golang.org/x/crypto/openpgp/packet.Read')
        functions.sort()
        self.symbols['function_count'] = self.candidate['binary_functions']['count'] = len(functions)
        self.candidate['binary_functions']['names_sha256'] = EVIDENCE.sha(
            json.dumps(functions, separators=(',', ':')).encode())
        with self.assertRaisesRegex(ValueError, 'actual executable function'):
            self.validate()

    def test_openpgp_notice_cannot_describe_another_module_version(self):
        self.streams['binary'][-1]['finding']['trace'][0]['version'] = 'v0.57.0'
        with self.assertRaisesRegex(ValueError, 'Wrong legacy OpenPGP module'):
            self.validate()

    def test_new_advisory_requires_review(self):
        self.streams['source'][-1]['finding']['osv'] = 'GO-UNREVIEWED'
        with self.assertRaisesRegex(ValueError, 'Unexpected independent'):
            self.validate()

    def test_missing_advisory_body_is_rejected(self):
        del self.streams['source'][2]
        with self.assertRaisesRegex(ValueError, 'authoritative advisory body'):
            self.validate()

    def test_analyzer_error_message_is_rejected(self):
        self.streams['binary'].append({'error': 'database unavailable'})
        with self.assertRaisesRegex(ValueError, 'service failure'):
            self.validate()

    def test_missing_upstream_provenance_fails_closed(self):
        with self.assertRaises(FileNotFoundError):
            EVIDENCE.validate_upstream(self.directory)

    def test_replaced_module_build_information_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Unsupported/replaced'):
            EVIDENCE.buildinfo('fixture: go1.27.3\n\t=>\tlocal/module\n')

    def test_truncated_stream_is_rejected(self):
        with self.assertRaises(json.JSONDecodeError):
            EVIDENCE.messages(b'{"config":')


class TrivyCiTrustTest(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('auxiliary', ROOT / 'scripts/validate-auxiliary-containers.py')
        self.policy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.policy)
        self.contract = json.loads(self.policy.CONTRACT.read_text())

    def test_scanner_cannot_be_removed_from_governance(self):
        self.contract['images']['scanner']['governed'] = False
        with self.assertRaisesRegex(ValueError, 'governance'):
            self.policy.inventory(self.contract)

    def test_scanner_threshold_cannot_be_lowered(self):
        self.assertIn('scanner', self.policy.inventory(self.contract))
        for threshold in (['CRITICAL'], ['HIGH'], []):
            contract = copy.deepcopy(self.contract)
            contract['images']['scanner']['threshold'] = threshold
            with self.subTest(threshold=threshold), self.assertRaisesRegex(ValueError, '^Wrong threshold$'):
                self.policy.inventory(contract)

    def test_stale_builder_is_rejected_by_unmocked_inventory(self):
        self.contract['images']['scanner-builder']['go_version'] = '1.27.3'
        with self.assertRaisesRegex(ValueError, 'unreviewed candidate compiler image: scanner-builder'):
            self.policy.inventory(self.contract)

    def test_missing_reproducible_build_receipt_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(FileNotFoundError):
                EVIDENCE.validate_build(json.loads(EVIDENCE.CONTRACT.read_text()), Path(temporary), 'current')

    def test_upstream_attestation_cannot_be_claimed_for_rebuilt_executable(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'upstream.json'
            path.write_text(json.dumps({'verified': True, 'image': self.contract['images']['scanner']['reference']}))
            with self.assertRaisesRegex(ValueError, 'upstream source'):
                EVIDENCE.validate_upstream(Path(temporary))


if __name__ == '__main__':
    unittest.main()
