"""Offline mutations of the candidate's identity and fail-closed advisory contract."""
import copy
import gzip
import importlib.util
import json
import struct
import tarfile
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from test_go_advisory_acquisition import NOW, MODIFIED, fixture

ROOT = Path(__file__).parents[2]
SPEC = importlib.util.spec_from_file_location('policy', ROOT / 'scripts/validate-auxiliary-containers.py')
POLICY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POLICY)
CANDIDATE = POLICY.CANDIDATE
BUILD_SPEC = importlib.util.spec_from_file_location('build', ROOT / 'scripts/build-ryuk-candidate.py')
BUILD = importlib.util.module_from_spec(BUILD_SPEC)
BUILD_SPEC.loader.exec_module(BUILD)


class CandidateEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        clock_patch = patch.object(CANDIDATE.ADVISORY, 'datetime', wraps=datetime)
        clock = clock_patch.start()
        self.addCleanup(clock_patch.stop)
        clock.now.return_value = NOW
        self.candidate = json.loads(CANDIDATE.CONTRACT.read_text())
        self.image = copy.deepcopy(POLICY.read(POLICY.CONTRACT)['images']['ryuk'])
        self.image['go_version'] = self.candidate['go_version']
        header = bytearray(64)
        header[:7] = b'\x7fELF\x02\x01\x01'
        struct.pack_into('<HH', header, 16, 2, 62)
        binary = bytes(header) + b'candidate fixture'
        reference, image_id, config, layer, archive = BUILD.image_archive(binary, b'ca fixture')
        self.candidate.update({'image_reference': reference, 'image_id': image_id,
            'binary_sha256': CANDIDATE.sha(binary), 'repeat_sha256': CANDIDATE.sha(binary),
            'archive_sha256': CANDIDATE.sha(archive), 'layer_sha256': CANDIDATE.sha(layer),
            'upstream_archive_sha256': CANDIDATE.sha(b'archive fixture'),
            'filesystem': {'bin/ryuk': {'sha256': CANDIDATE.sha(binary), 'size': len(binary)},
                          'etc/ssl/certs/ca-certificates.crt': {'sha256': CANDIDATE.sha(b'ca fixture'), 'size': 10}}})
        self.image['reference'] = reference
        self.image['identity']['sha256'] = self.candidate['binary_sha256']
        self.put('ryuk', binary)
        self.put('ryuk.repeat', binary)
        self.put('image.tar', archive)
        self.put('image-config.json', config)
        self.put('upstream.tar.gz', b'archive fixture')
        metadata = self.candidate['buildinfo']
        text = '/evidence/ryuk: go' + metadata['go_version'] + '\n\tpath\t' + metadata['path'] + '\n\tmod\t' + metadata['main_module'] + '\t(devel)\t\n'
        for name, dep in metadata['dependencies'].items():
            text += '\tdep\t' + name + '\t' + dep['version'] + '\t' + dep['sum'] + '\n'
        for key, value in metadata['build'].items():
            text += '\tbuild\t' + key + '=' + value + '\n'
        self.put('buildinfo.txt', text.encode())
        mod = 'module ' + metadata['main_module'] + '\nrequire (\n'
        sums = ''
        modules, packages = [], [{'ImportPath': metadata['main_module'], 'Name': 'main'}]
        selected = [{'Path': metadata['main_module'], 'Main': True}]
        for name, dep in metadata['dependencies'].items():
            mod += '\t' + name + ' ' + dep['version'] + '\n'
            sums += name + ' ' + dep['version'] + ' ' + dep['sum'] + '\n'
            modules.append({'path': name, 'version': dep['version']})
            selected.append({'Path': name, 'Version': dep['version'], 'Sum': dep['sum']})
            packages.append({'ImportPath': name + '/fixture', 'Module': {
                'Path': name, 'Version': dep['version'], 'Sum': dep['sum']}})
        mod += ')\n'
        self.put('source/go.mod', mod.encode())
        self.put('source/go.sum', sums.encode())
        self.candidate['source_files'] = {name: CANDIDATE.sha((self.directory / 'source' / name).read_bytes())
                                         for name in ['go.mod', 'go.sum']}
        self.put('source-packages.json', '\n'.join(json.dumps(p) for p in packages).encode())
        self.put('source-modules.json', '\n'.join(json.dumps(m) for m in selected).encode())
        compiled = sorted(p['ImportPath'] for p in packages)
        self.candidate['source_packages'] = {'count': len(compiled), 'imports_sha256':
            CANDIDATE.sha(json.dumps(compiled, separators=(',', ':')).encode())}
        self.candidate['selected_modules'] = CANDIDATE.BINARY.selected_modules(selected, metadata)
        tools = {name: name.encode() for name in BUILD.SDK_TOOLS}
        sdk = gzip.compress(BUILD.tar_bytes({'go/' + name: (data, 0o755) for name, data in tools.items()}), mtime=0)
        self.candidate['sdk_sha256'] = CANDIDATE.sha(sdk)
        self.candidate['sdk_tools'] = {name: CANDIDATE.sha(data) for name, data in tools.items()}
        self.sdk_sha, self.sdk_tools = self.candidate['sdk_sha256'], self.candidate['sdk_tools'].copy()
        self.put(BUILD.SDK_ARCHIVE, sdk)
        self.put('compiler-proof.json', json.dumps({'compiler': 'go' + BUILD.GO_VERSION,
            'builder': BUILD.BUILDER, 'sdk_sha256': self.sdk_sha, 'tools': self.sdk_tools}).encode())
        self.put('govulncheck', b'tool fixture')
        self.candidate['tool_sha256'] = CANDIDATE.sha(b'tool fixture')
        self.put('govulncheck-buildinfo.txt', ('/evidence/govulncheck: go' + metadata['go_version'] + '\n'
            '\tpath\tgolang.org/x/vuln/cmd/govulncheck\n\tmod\tgolang.org/x/vuln\tv1.8.0\t'
            + self.candidate['govulncheck_sum'] + '\n').encode())
        self.receipt = {k: v for k, v in self.candidate.items() if k not in ['proof', 'source_authority', 'applicability', 'buildinfo']}
        self.receipt['repository_head'] = 'head fixture'
        self.receipt['tool_sha256'] = CANDIDATE.sha(b'tool fixture')
        self.receipt['evidence_hashes'] = {name: CANDIDATE.sha((self.directory / name).read_bytes())
            for name in ['buildinfo.txt', 'source-packages.json', 'source-modules.json', 'govulncheck-buildinfo.txt']}
        self.receipt['analysis'] = {}
        self.put('tests/fixture_test.go', b'test fixture')
        self.put('client-tests.jsonl', b'{"Action":"pass","Test":"TestReview"}\n')
        self.test_contract = self.directory / 'client-contract.json'
        files = {'fixture_test.go': CANDIDATE.sha(b'test fixture')}
        self.put(self.test_contract.name, json.dumps({'source_files': files, 'passed_tests': ['TestReview']}).encode())
        self.receipt['client_tests'] = {'status': 0, 'source_files': files,
            'output_sha256': CANDIDATE.sha((self.directory / 'client-tests.jsonl').read_bytes())}
        for mode in ['source', 'binary']:
            stream = [{'config': {'scan_mode': mode, 'scan_level': 'symbol', 'scanner_name': 'govulncheck',
                       'scanner_version': 'v1.8.0', 'db': 'https://vuln.go.dev',
                       'db_last_modified': MODIFIED}},
                      {'SBOM': {'go_version': 'go' + metadata['go_version'], 'roots': [metadata['main_module']], 'modules': modules}}]
            self.put(mode + '-govulncheck.json', '\n'.join(json.dumps(m) for m in stream).encode())
            self.receipt['analysis'][mode] = fixture(self.directory, mode)
        self.save()
        now = datetime.now(timezone.utc)
        self.evidence = {'reference': reference, 'platform': 'linux/amd64', 'image_id': image_id,
            'resolved_digest': image_id, 'identity': self.image['identity'], 'identity_authority': 'local-configuration-and-archive',
            'database_status': 0, 'scanner_status': 0, 'sbom_status': 0, 'independent_scanner_integrity': False,
            'timestamp': now.isoformat(), 'database': {'Version': 2, 'UpdatedAt': (now - timedelta(hours=1)).isoformat(),
                'NextUpdate': (now + timedelta(hours=2)).isoformat()}, 'installed_os_packages': {}, 'artifact_name': '/input/ryuk.tar'}
        packages = [{'Name': n, 'Version': d['version'], 'Identifier': {'PURL': 'pkg:golang/' + n + '@' + d['version']}}
                    for n, d in metadata['dependencies'].items()]
        packages += [{'Name': 'stdlib', 'Version': 'v' + metadata['go_version'], 'Identifier': {
                         'PURL': 'pkg:golang/stdlib@v' + metadata['go_version']}},
                     {'Name': metadata['main_module'], 'Relationship': 'root', 'Identifier': {'PURL': 'pkg:golang/' + metadata['main_module']}}]
        self.report = {'SchemaVersion': 2, 'ArtifactType': 'container_image', 'ArtifactName': '/input/ryuk.tar',
            'Metadata': {'ImageID': image_id}, 'Trivy': {'Version': '0.75.0'}, 'Results': [
                {'Target': 'bin/ryuk', 'Type': 'gobinary', 'Class': 'lang-pkgs', 'Packages': packages}]}
        self.bom = {'bomFormat': 'CycloneDX', 'specVersion': '1.7', 'metadata': {'component': {
            'name': '/input/ryuk.tar', 'properties': [{'name': 'aquasecurity:trivy:ImageID', 'value': image_id}]}},
            'components': [{'purl': p['Identifier']['PURL']} for p in packages]}

    def put(self, name, data):
        path = self.directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def save(self):
        self.put('build-receipt.json', json.dumps(self.receipt).encode())
        self.put('candidate.json', json.dumps(self.candidate).encode())

    def validate(self):
        self.save()
        with patch.object(CANDIDATE, 'CONTRACT', self.directory / 'candidate.json'), \
                patch.multiple(CANDIDATE.BUILD, SDK_SHA=self.sdk_sha, SDK_TOOLS=self.sdk_tools), \
                patch.object(CANDIDATE.CLIENT_TESTS, 'CONTRACT', self.test_contract), \
                patch.object(POLICY.subprocess, 'check_output', return_value='head fixture'):
            return POLICY.validate(self.image, self.evidence, self.report, self.bom, '0.75.0', self.directory)

    def test_patched_candidate_clears_standard_library_gate(self):
        self.assertEqual([], self.validate()['blocked'])

    def test_authentic_previous_go_1_26_9_reports_cannot_authorize_current_candidate(self):
        retained = ROOT / 'scripts/tests/fixtures/ryuk-go-1.26.9'
        proof = json.loads((retained / 'provenance.json').read_text())
        for mode in ['source', 'binary']:
            clean = (self.directory / (mode + '-govulncheck.json')).read_bytes()
            data = gzip.decompress((retained / (mode + '-govulncheck.json.gz')).read_bytes())
            self.assertEqual(proof['analysis'][mode]['sha256'], CANDIDATE.sha(data))
            self.put(mode + '-govulncheck.json', data)
            stream = CANDIDATE.messages(data)
            self.receipt['analysis'][mode] = fixture(self.directory, mode,
                modified=stream[0]['config']['db_last_modified'])
            with self.assertRaisesRegex(ValueError, 'Wrong source/binary Go identity'):
                self.validate()
            self.put(mode + '-govulncheck.json', clean)
            self.receipt['analysis'][mode] = fixture(self.directory, mode)

    def test_authentic_go_1_26_10_reports_cannot_authorize_current_candidate(self):
        retained = ROOT / 'scripts/tests/fixtures/ryuk-go-1.26.10'
        proof = json.loads((retained / 'provenance.json').read_text())
        observed = datetime.fromisoformat(proof['observed_at'].replace('Z', '+00:00'))
        CANDIDATE.ADVISORY.datetime.now.return_value = observed
        for mode in ['source', 'binary']:
            data = gzip.decompress((retained / (mode + '-govulncheck.json.gz')).read_bytes())
            self.assertEqual(proof['analysis'][mode]['sha256'], CANDIDATE.sha(data))
            self.put(mode + '-govulncheck.json', data)
            stream = CANDIDATE.messages(data)
            self.receipt['analysis'][mode] = fixture(self.directory, mode,
                modified=stream[0]['config']['db_last_modified'], now=observed)
        with self.assertRaisesRegex(ValueError, 'Wrong source/binary Go identity'):
            self.validate()

    def test_retained_go_1_26_11_streams_and_original_acquisitions_replay(self):
        candidate = json.loads(CANDIDATE.CONTRACT.read_text())
        retained = ROOT / candidate['proof']['retained_reports']
        with tarfile.open(retained) as archive:
            binding = json.load(archive.extractfile('binding.json'))
            self.assertEqual(candidate['proof']['harness_commit'], binding['harness_commit'])
            self.assertEqual(candidate['proof']['repository_head'], binding['candidate_commit'])
            for run in ('first', 'repeat'):
                directory = self.directory / run
                directory.mkdir()
                names = ['build-receipt.json']
                names += [f'{mode}-{kind}.json' for mode in ('source', 'binary')
                          for kind in ('govulncheck', 'go-acquisition', 'db-before', 'db-after')]
                for name in names:
                    (directory / name).write_bytes(archive.extractfile(f'{run}/{name}').read())
                receipt_data = (directory / 'build-receipt.json').read_bytes()
                receipt = json.loads(receipt_data)
                original = candidate['proof']['builds'][run]
                self.assertEqual(binding['candidate_commit'], receipt['repository_head'])
                self.assertEqual(original['build_receipt_sha256'], CANDIDATE.sha(receipt_data))
                self.assertEqual(original['analysis'], receipt['analysis'])
                acquisition = json.loads((directory / 'binary-go-acquisition.json').read_bytes())
                checked_at = CANDIDATE.ADVISORY.timestamp(acquisition['completed_at']) + timedelta(seconds=1)
                CANDIDATE.ADVISORY.datetime.now.return_value = checked_at
                historical = {**candidate, 'go_version': candidate['proof']['go_version']}
                CANDIDATE.validate_advisory_analysis(historical, receipt, directory, candidate['buildinfo'])

    def test_vulnerable_go_standard_library_cannot_be_a_clean_candidate(self):
        current = ('go' + self.candidate['go_version']).encode()
        self.put('buildinfo.txt', (self.directory / 'buildinfo.txt').read_bytes().replace(current, b'go1.23.12'))
        with self.assertRaises(ValueError): self.validate()

    def test_previous_go_candidates_cannot_reauthorize_themselves(self):
        for version in ['1.26.8', '1.26.9', '1.26.10', '1.26.11']:
            with self.subTest(version=version):
                self.candidate['go_version'] = self.image['go_version'] = version
                self.candidate['buildinfo']['go_version'] = version
                with self.assertRaisesRegex(ValueError, 'Wrong candidate identity'): self.validate()

    def test_all_new_advisories_block_without_a_reachable_symbol(self):
        before = json.loads((ROOT / '.github/security/ryuk/go-1.26.8-advisories.json').read_text())
        self.assertEqual((13, 12), (before['analysis']['source']['distinct'], before['analysis']['binary']['distinct']))
        for advisory in before['advisories']:
            self.assertTrue(any(a['package']['name'] == 'stdlib'
                and any({'fixed': '1.26.9'} in r['events'] for r in a['ranges'])
                for a in advisory['affected']), advisory['id'])
        for mode in ['source', 'binary']:
            path = self.directory / (mode + '-govulncheck.json')
            clean = path.read_bytes()
            for advisory in before['advisories']:
                if mode not in advisory['finding_examples']:
                    continue
                with self.subTest(mode=mode, advisory=advisory['id']):
                    finding = copy.deepcopy(advisory['finding_examples'][mode])
                    # Package-level findings must block even without a function trace.
                    finding['trace'] = [{'module': 'stdlib', 'version': 'v1.26.8'}]
                    self.put(path.name, clean + b'\n' + json.dumps({'finding': finding}).encode())
                    self.receipt['analysis'][mode] = fixture(self.directory, mode)
                    with self.assertRaisesRegex(ValueError, 'advisory findings'): self.validate()
            self.put(path.name, clean)
            self.receipt['analysis'][mode] = fixture(self.directory, mode)

    def test_compromised_intermediate_advisory_blocks_every_retained_finding_level(self):
        before = json.loads((ROOT / '.github/security/ryuk/go-1.26.9-advisories.json').read_text())
        self.assertEqual('1.26.9', before['previous_candidate']['go_version'])
        self.assertEqual('1.26.10', before['fixed_go_version'])
        advisory = before['advisories'][0]
        self.assertEqual('GO-2026-6809', advisory['id'])
        self.assertIn('CVE-2026-111943', advisory['aliases'])
        for mode in ['source', 'binary']:
            self.assertEqual(3, len(before['findings'][mode]))
            path = self.directory / (mode + '-govulncheck.json')
            clean = path.read_bytes()
            for finding in before['findings'][mode]:
                with self.subTest(mode=mode, trace=finding['trace'][0]):
                    self.put(path.name, clean + b'\n' + json.dumps({'finding': finding}).encode())
                    self.receipt['analysis'][mode] = fixture(self.directory, mode)
                    with self.assertRaisesRegex(ValueError, 'advisory findings'):
                        self.validate()
            self.put(path.name, clean)
            self.receipt['analysis'][mode] = fixture(self.directory, mode)

    def test_wrong_builder_digest_fails_closed(self):
        self.receipt['builder'] = self.receipt['builder'].split('@')[0] + '@sha256:' + 'a' * 64
        with self.assertRaisesRegex(ValueError, 'identity drift'): self.validate()

    def test_changed_module_checksum_fails_even_with_updated_source_receipts(self):
        path = self.directory / 'source/go.sum'
        self.put('source/go.sum', path.read_bytes().replace(b'h1:', b'h2:', 1))
        self.candidate['source_files']['go.sum'] = CANDIDATE.sha(path.read_bytes())
        self.receipt['source_files']['go.sum'] = self.candidate['source_files']['go.sum']
        with self.assertRaisesRegex(ValueError, 'source/module mismatch'): self.validate()

    def test_unrecognized_candidate_image_fails_closed(self):
        self.image['reference'] = 'local/unreviewed-ryuk:latest'
        with self.assertRaises(ValueError): self.validate()

    def test_tampered_go_database_revision_fails_closed(self):
        for mode in ['source', 'binary']:
            path = self.directory / (mode + '-govulncheck.json')
            stream = CANDIDATE.messages(path.read_bytes())
            stream[0]['config']['db_last_modified'] = '2026-10-07T00:00:00Z'
            self.put(path.name, '\n'.join(json.dumps(m) for m in stream).encode())
            self.receipt['analysis'][mode] = fixture(self.directory, mode)
            with self.assertRaisesRegex(ValueError, 'contradictory Go database revision'): self.validate()

    def test_standard_library_high_or_critical_is_always_blocking(self):
        before = json.loads((ROOT / '.github/security/ryuk/official-0.14.0-advisories.json').read_text())
        for finding in before['advisories']:
            if finding['PkgName'] == 'stdlib' and finding['Severity'] in {'HIGH', 'CRITICAL'}:
                self.report['Results'][0]['Vulnerabilities'] = [{'VulnerabilityID': finding['VulnerabilityID'],
                    'Severity': finding['Severity'], 'PkgName': 'stdlib',
                    'InstalledVersion': 'v' + self.candidate['go_version']}]
                self.assertEqual(finding['VulnerabilityID'], self.validate()['blocked'][0]['id'])

    def test_source_binary_module_version_mismatch_fails(self):
        self.put('source/go.mod', (self.directory / 'source/go.mod').read_bytes().replace(b'v0.6.1', b'v0.6.0'))
        with self.assertRaises(ValueError): self.validate()

    def test_docker_high_is_blocking_without_any_decision(self):
        for cve in ['CVE-2026-41567', 'CVE-2026-42306']:
            self.report['Results'][0]['Vulnerabilities'] = [{'VulnerabilityID': cve, 'Severity': 'HIGH',
                'PkgName': 'github.com/moby/moby/client', 'InstalledVersion': 'v0.6.1'}]
            self.assertEqual(cve, self.validate()['blocked'][0]['id'])

    def test_one_cve_decision_cannot_suppress_another(self):
        self.image['applicability'] = [{'id': 'CVE-2026-41567'}]
        with self.assertRaisesRegex(ValueError, 'applicability'): self.validate()

    def test_ryuk_decision_cannot_leak_to_another_image(self):
        image = copy.deepcopy(POLICY.read(POLICY.CONTRACT)['images']['scanner'])
        image['applicability'] = [{'id': 'CVE-2026-41567', 'image': self.image['reference']}]
        with self.assertRaisesRegex(ValueError, 'applicability'):
            POLICY.validate(image, {}, {}, {}, '0.75.0')

    def test_source_sha_drift_invalidates_evidence(self):
        self.receipt['upstream_source_sha'] = 'a' * 40
        with self.assertRaises(ValueError): self.validate()

    def test_binary_sha_drift_invalidates_evidence(self):
        self.put('ryuk', (self.directory / 'ryuk').read_bytes() + b'drift')
        with self.assertRaises(ValueError): self.validate()

    def test_image_config_drift_invalidates_evidence(self):
        self.put('image-config.json', b'{}')
        with self.assertRaises(ValueError): self.validate()

    def test_rehashed_image_archive_with_altered_layer_is_rejected(self):
        path = self.directory / 'image.tar'
        with tarfile.open(path) as saved:
            layers = json.load(saved.extractfile('manifest.json'))[0]['Layers']
            files = {m.name: (saved.extractfile(m).read(), m.mode) for m in saved.getmembers()}
        layer, mode = files[layers[0]]
        files[layers[0]] = (layer + b'drift', mode)
        archive = BUILD.tar_bytes(files)
        self.put(path.name, archive)
        self.candidate['archive_sha256'] = self.receipt['archive_sha256'] = CANDIDATE.sha(archive)
        with self.assertRaisesRegex(ValueError, 'layer drift'):
            self.validate()

    def test_actual_sdk_bytes_are_required_even_with_the_original_receipt(self):
        path = self.directory / BUILD.SDK_ARCHIVE
        self.put(path.name, path.read_bytes() + b'changed SDK')
        with self.assertRaisesRegex(ValueError, 'official Go compiler archive'):
            self.validate()

    def test_stale_compiler_proof_is_rejected_with_an_unchanged_sdk(self):
        path = self.directory / 'compiler-proof.json'
        self.put(path.name, path.read_bytes().replace(('go' + BUILD.GO_VERSION).encode(), b'go1.26.11'))
        with self.assertRaisesRegex(ValueError, 'compiler proof mismatch'):
            self.validate()

    def test_module_version_drift_invalidates_evidence(self):
        self.receipt['source_files']['go.mod'] = 'a' * 64
        with self.assertRaises(ValueError): self.validate()

    def test_reachable_vulnerable_function_invalidates_evidence(self):
        path = self.directory / 'source-govulncheck.json'
        self.put(path.name, path.read_bytes() + b'\n{"finding":{"osv":"GO-2026-5746","trace":[{"function":"containerExtractToDir"}]}}')
        self.receipt['analysis']['source'] = fixture(self.directory, 'source')
        with self.assertRaisesRegex(ValueError, 'advisory findings'): self.validate()

    def test_daemon_package_in_source_graph_invalidates_evidence(self):
        path = self.directory / 'source-packages.json'
        self.put(path.name, path.read_bytes() + b'\n{"ImportPath":"github.com/moby/moby/v2/daemon"}')
        self.receipt['evidence_hashes'][path.name] = CANDIDATE.sha(path.read_bytes())
        with self.assertRaisesRegex(ValueError, 'compiled Ryuk package'): self.validate()

    def test_uncompiled_selected_module_cannot_drift_after_rehashing(self):
        path = self.directory / 'source-modules.json'
        self.put(path.name, path.read_bytes() + b'\n{"Path":"example.invalid/extra","Version":"v1.2.3"}')
        self.receipt['evidence_hashes'][path.name] = CANDIDATE.sha(path.read_bytes())
        with self.assertRaisesRegex(ValueError, 'Selected Ryuk module graph changed'):
            self.validate()

    def test_missing_source_mode_evidence_invalidates_evidence(self):
        (self.directory / 'source-govulncheck.json').unlink()
        with self.assertRaises(OSError): self.validate()

    def test_missing_binary_mode_evidence_invalidates_evidence(self):
        (self.directory / 'binary-govulncheck.json').unlink()
        with self.assertRaises(OSError): self.validate()

    def test_expired_applicability_cannot_be_accepted(self):
        self.image['applicability'] = [{'id': 'CVE-2026-41567', 'expires': '2000-01-01'}]
        with self.assertRaisesRegex(ValueError, 'applicability'): self.validate()

    def test_stale_trivy_database_still_blocks_candidate(self):
        self.evidence['database']['NextUpdate'] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        with self.assertRaisesRegex(ValueError, 'stale database'): self.validate()

    def test_wrong_execution_image_id_blocks_candidate(self):
        self.evidence['image_id'] = 'sha256:' + 'a' * 64
        with self.assertRaises(ValueError): self.validate()

    def test_analysis_failure_cannot_be_clean(self):
        self.receipt['analysis']['source']['status'] = 1
        with self.assertRaisesRegex(ValueError, 'failed source'): self.validate()

    def test_missing_failed_or_skipped_client_tests_block(self):
        for events in [[], [{'Action': 'fail', 'Test': 'TestReview'}], [{'Action': 'skip', 'Test': 'TestReview'}]]:
            self.put('client-tests.jsonl', '\n'.join(json.dumps(event) for event in events).encode())
            self.receipt['client_tests']['output_sha256'] = CANDIDATE.sha((self.directory / 'client-tests.jsonl').read_bytes())
            with self.assertRaisesRegex(ValueError, 'Ryuk client contract tests'): self.validate()

    def test_client_test_source_or_output_drift_blocks(self):
        self.put('tests/fixture_test.go', b'changed test')
        with self.assertRaisesRegex(ValueError, 'client test source'): self.validate()
        self.put('tests/fixture_test.go', b'test fixture')
        self.put('client-tests.jsonl', b'{}')
        with self.assertRaises((ValueError, KeyError)): self.validate()

    def test_legacy_daemon_advisory_provenance_is_preserved(self):
        before = json.loads((ROOT / '.github/security/ryuk/official-0.14.0-govulncheck-advisories.json').read_text())
        for cve, symbol in [('CVE-2026-41567', 'Daemon.containerExtractToDir'), ('CVE-2026-42306', 'Daemon.openContainerFS')]:
            advisory = next(a for a in before['advisories'] if cve in a['aliases'])
            legacy = next(a for a in advisory['affected'] if a['package']['name'] == 'github.com/docker/docker')
            self.assertEqual([{'type': 'SEMVER', 'events': [{'introduced': '0'}]}], legacy['ranges'])
            self.assertEqual([{'path': 'github.com/docker/docker/daemon', 'symbols': [symbol]}],
                             legacy['ecosystem_specific']['imports'])


if __name__ == '__main__':
    unittest.main()
