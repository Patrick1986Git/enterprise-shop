import importlib.util
import copy
import hashlib
import io
import json
import os
import ssl
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from test_github_api import TOKEN, limited, response


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('builder_security', ROOT / 'scripts/validate-builder-security.py')
POLICY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POLICY)


class BuilderStagePolicyTest(unittest.TestCase):
    def test_current_distinct_jdk_builder_and_jre_runtime_are_reviewed(self):
        POLICY.validate_stages((ROOT / 'Dockerfile').read_text())

    def test_unreviewed_stage_or_identity_requires_a_policy_decision(self):
        dockerfile = (ROOT / 'Dockerfile').read_text()
        for changed in (dockerfile.replace('21-jdk-jammy', '21-jre-jammy'),
                        dockerfile.replace(' AS builder', ' AS runtime'),
                        dockerfile + '\nFROM alpine AS generator\nRUN make artifact\n'):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                POLICY.validate_stages(changed)

    def test_unreviewed_apt_commands_fail_in_both_stages(self):
        dockerfile = (ROOT / 'Dockerfile').read_text()
        for stage, packages in (('builder', 'unzip libssl3'), ('runtime', 'curl libssl3 openssl')):
            install = f'&& apt-get install --no-install-recommends --no-remove -y {packages} libc-bin libc6 locales'
            self.assertIn(install, dockerfile)
            for replacement in (install.removesuffix(' locales'),
                                install.replace('install ', 'install --allow-unauthenticated '),
                                install.replace('&& ', '|| '),
                                install + ' && apt-get upgrade -y'):
                with self.subTest(stage=stage, replacement=replacement):
                    with self.assertRaisesRegex(ValueError, f'Unreviewed {stage} APT'):
                        POLICY.validate_stages(dockerfile.replace(install, replacement))


class BuilderEvidencePolicyTest(unittest.TestCase):
    def setUp(self):
        self.packages = {'unzip': '6.0-26ubuntu3.2', 'openssl': '3.0.2-test', 'bash': '5.1-test'}
        self.report = {
            'SchemaVersion': 2, 'ArtifactType': 'container_image', 'ArtifactName': 'enterprise-shop/builder:ci',
            'Trivy': {'Version': '0.75.0'},
            'Metadata': {'ImageID': 'sha256:test', 'OS': {'Family': 'ubuntu', 'Name': '22.04'}},
            'Results': [{'Class': 'os-pkgs', 'Type': 'ubuntu', 'Target': 'Ubuntu',
                         'Packages': [{'Name': k, 'Version': v} for k, v in self.packages.items()],
                         'Vulnerabilities': []}],
        }
        self.bom = {'bomFormat': 'CycloneDX', 'specVersion': '1.7',
                    'metadata': {'component': {'name': 'enterprise-shop/builder:ci',
                        'properties': [{'name': 'aquasecurity:trivy:ImageID', 'value': 'sha256:test'}]}},
                    'components': [{'name': k, 'version': v, 'purl': f'pkg:deb/ubuntu/{k}@{v}'}
                                   for k, v in self.packages.items()]}

    def validate(self, scanner=0, sbom=0, database=0):
        return POLICY.validate_image(self.report, self.bom, self.packages, 'sha256:test', scanner, sbom, database)

    def test_complete_installed_unzip_raw_and_cyclonedx_evidence_passes(self):
        result = self.validate()
        self.assertEqual('6.0-26ubuntu3.2', result['unzip'])
        self.assertEqual([], result['blocked'])
        self.assertEqual(3, result['dpkg_package_count'])

    def test_builder_high_and_critical_fail_without_fix_or_reachability_exceptions(self):
        for severity in ('HIGH', 'CRITICAL'):
            self.report['Results'][0]['Vulnerabilities'] = [
                {'Severity': severity, 'VulnerabilityID': 'CVE-TEST',
                 'PkgName': 'unzip', 'InstalledVersion': self.packages['unzip']}]
            self.assertEqual(severity, self.validate()['blocked'][0]['severity'])

    def test_runtime_or_postgres_gosu_exceptions_cannot_exempt_builder_findings(self):
        self.report['Results'].append({'Class': 'lang-pkgs', 'Type': 'gobinary',
            'Target': 'usr/local/bin/gosu', 'Packages': [{'Name': 'stdlib', 'Version': '1.24.0'}],
            'Vulnerabilities': [{'Severity': 'CRITICAL', 'VulnerabilityID': 'CVE-2025-68121',
                                 'PkgName': 'stdlib', 'InstalledVersion': '1.24.0'}]})
        self.assertEqual('CVE-2025-68121', self.validate()['blocked'][0]['id'])

    def test_missing_or_malformed_raw_evidence_fails(self):
        for report in ({}, [], {'SchemaVersion': 2}, {**self.report, 'Results': []},
                       {**self.report, 'Trivy': {'Version': 'unknown'}}):
            self.report = report
            with self.assertRaises((ValueError, TypeError, KeyError)):
                self.validate()

    def test_scanner_database_or_sbom_failure_cannot_become_clean(self):
        for statuses in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (True, 0, 0)):
            with self.subTest(statuses=statuses), self.assertRaises(ValueError):
                self.validate(*statuses)

    def test_missing_wrong_or_incomplete_builder_sbom_fails(self):
        for bom in ({}, {**self.bom, 'components': []},
                    {**self.bom, 'components': self.bom['components'][1:]},
                    {**self.bom, 'metadata': {'component': {'name': 'enterprise-shop/app:ci'}}}):
            self.bom = bom
            with self.assertRaises((ValueError, KeyError)):
                self.validate()

    def test_omitted_raw_unzip_or_changed_version_fails(self):
        self.report['Results'][0]['Packages'].pop(0)
        with self.assertRaises(ValueError):
            self.validate()

    def test_wrong_image_or_os_cannot_reuse_clean_evidence(self):
        self.report['Metadata']['ImageID'] = 'sha256:other'
        with self.assertRaises(ValueError):
            self.validate()

    def test_malformed_vulnerability_container_cannot_become_clean(self):
        for malformed in ({}, 'clean', False):
            self.report['Results'][0]['Vulnerabilities'] = malformed
            with self.assertRaises(ValueError):
                self.validate()

    def test_debian_epoch_and_release_are_part_of_the_scanned_identity(self):
        self.assertEqual('1:3.8-0ubuntu2.1', POLICY.package_version(
            {'Version': '3.8', 'Epoch': 1, 'Release': '0ubuntu2.1'}))
        self.assertEqual('6.0-26ubuntu3.2', POLICY.package_version(
            {'Version': '6.0', 'Release': '26ubuntu3.2'}))

    def test_installed_dpkg_inventory_is_not_a_hand_maintained_tool_list(self):
        text = '\n'.join(f'{k}\t{v}\tamd64\tinstalled\t{k}' for k, v in self.packages.items())
        self.assertEqual((self.packages, {}), POLICY.dpkg_inventory(text, 'builder'))
        with self.assertRaises(ValueError):
            POLICY.dpkg_inventory('bash\t5.1\tamd64\tinstalled\tbash', 'builder')

    def test_installed_glibc_inventory_accepts_fixed_and_later_debian_revisions(self):
        text = (
            'libc-bin\t2.35-0ubuntu3.19\tamd64\tinstalled\tglibc\n'
            'libc6\t2.35-0ubuntu3.20\tamd64\tinstalled\tglibc\n'
            'locales\t2.35-0ubuntu3.100\tall\tinstalled\tglibc\n'
            'bash\t5.1\tamd64\tinstalled\tbash\n'
        )
        _, glibc = POLICY.dpkg_inventory(text, 'runtime')
        self.assertEqual({'libc-bin', 'libc6', 'locales'}, glibc.keys())
        POLICY.validate_glibc_inventory(glibc, 'runtime')

    def test_each_glibc_package_must_be_installed_and_fixed(self):
        fixed = {name: '2.35-0ubuntu3.19' for name in ('libc-bin', 'libc6', 'locales')}
        for stage in ('builder', 'runtime'):
            for missing in fixed:
                incomplete = {name: version for name, version in fixed.items() if name != missing}
                with self.subTest(stage=stage, missing=missing):
                    with self.assertRaisesRegex(ValueError, f'{stage} is missing.*{missing}'):
                        POLICY.validate_glibc_inventory(incomplete, stage)
            for name in (*fixed, 'libc6-dev'):
                for version in ('2.35-0ubuntu3.18', '2.35-0ubuntu3.19~rc1'):
                    with self.subTest(stage=stage, package=name, version=version):
                        with self.assertRaisesRegex(ValueError, f'{stage} {name} has revision'):
                            POLICY.validate_glibc_inventory({**fixed, name: version}, stage)

    def test_duplicate_keys_or_truncated_json_fail(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'report.json'
            for payload in ('{"Results":[],"Results":[]}', '{'):
                path.write_text(payload)
                with self.assertRaises(ValueError):
                    POLICY.read_json(path)


class TemurinAdvisoryPolicyTest(unittest.TestCase):
    def vdr(self, bound='21.0.12', score=7.5):
        return {'bomFormat': 'CycloneDX', 'specVersion': '1.4',
                'metadata': {'component': {'name': 'Eclipse Temurin'}},
                'vulnerabilities': [{'id': 'CVE-2026-12345',
                    'affects': [{'ref': 'pkg:github/openjdk/jdk',
                                 'versions': [{'range': 'vers:generic/8u472|' + bound, 'status': 'affected'}]}],
                    'ratings': [{'method': 'CVSSv31', 'score': score}]}]}

    def test_java21_vendor_and_version_are_required(self):
        self.assertEqual('21.0.12.1', POLICY.java_version('IMPLEMENTOR="Eclipse Adoptium"\nJAVA_VERSION="21.0.12.1"\n'))
        for release in ('', 'IMPLEMENTOR="other"\nJAVA_VERSION="21.0.12"',
                        'IMPLEMENTOR="Eclipse Adoptium"\nJAVA_VERSION="22.0.1"'):
            with self.assertRaises(ValueError):
                POLICY.java_version(release)

    def test_same_feature_affected_version_and_earlier_block_high_or_critical(self):
        for version in ('21.0.12', '21.0.11', '21.0.1'):
            for score, severity in ((7.5, 'HIGH'), (9.8, 'CRITICAL')):
                self.assertEqual(severity, POLICY.jdk_findings(self.vdr(score=score), version)[0]['severity'])

    def test_fixed_patch_other_feature_or_low_severity_does_not_block(self):
        self.assertEqual([], POLICY.jdk_findings(self.vdr(), '21.0.12.1'))
        self.assertEqual([], POLICY.jdk_findings(self.vdr(bound='17.0.12'), '21.0.1'))
        self.assertEqual([], POLICY.jdk_findings(self.vdr(score=6.9), '21.0.1'))

    def test_missing_advisories_or_unsupported_applicability_fail_closed(self):
        for vdr in ({}, {**self.vdr(), 'vulnerabilities': []}, self.vdr(bound='>=21.0.1')):
            with self.assertRaises((ValueError, KeyError)):
                POLICY.jdk_findings(vdr, '21.0.12.1')

    def test_incomplete_duplicate_cannot_erase_complete_advisory_bounds(self):
        import copy
        vdr = self.vdr()
        vdr['vulnerabilities'][0]['description'] = 'The same vendor advisory'
        duplicate = copy.deepcopy(vdr['vulnerabilities'][0])
        duplicate['affects'][0].pop('versions')
        vdr['vulnerabilities'].append(duplicate)
        self.assertEqual(1, len(POLICY.jdk_findings(vdr, '21.0.1')))
        duplicate['description'] = 'Conflicting applicability'
        with self.assertRaises(ValueError):
            POLICY.jdk_findings(vdr, '21.0.1')

    def test_missing_or_nonfinite_severity_fails_closed(self):
        for score in (None, float('nan'), 11):
            with self.assertRaises(ValueError):
                POLICY.jdk_findings(self.vdr(score=score), '21.0.1')

    def test_variable_length_numeric_versions_preserve_every_component(self):
        for version in ('21', '21.0.13', '21.0.13.0.2', '21.0.13.0.2.1'):
            with self.subTest(version=version):
                self.assertEqual(tuple(map(int, version.split('.'))), POLICY.numeric_version(version))
        for version in ('21.0.13', '21.0.13.0.2', '21.0.13.0.2.1'):
            with self.subTest(observed_version=version):
                release = 'IMPLEMENTOR="Eclipse Adoptium"\nJAVA_VERSION="' + version + '"\n'
                self.assertEqual(version, POLICY.java_version(release))

    def test_feature_only_bound_does_not_establish_observed_temurin_release_identity(self):
        self.assertEqual((21,), POLICY.numeric_version('21'))
        with self.assertRaisesRegex(ValueError, 'Malformed/non-Java-21 Temurin version'):
            POLICY.java_version('IMPLEMENTOR="Eclipse Adoptium"\nJAVA_VERSION="21"\n')

    def test_build_pre_release_and_malformed_numeric_versions_fail_closed(self):
        for version in ('', '0', '021.0.13', '21.00.13', '21.0.13.0', '21..13', '21.-1.13',
                        '21.0.13+9', '21.0.13-ea', '21.0.13+9-LTS', '>=21.0.13',
                        '21.0.13|27', ' 21.0.13', '21.0.13\n', '٢١.0.13', None, 21, True):
            with self.subTest(version=version), self.assertRaises(ValueError):
                POLICY.numeric_version(version)

    def test_numeric_version_resource_limits_fail_without_truncation(self):
        versions = ('1' * (POLICY.MAX_VERSION_LENGTH + 1),
                    '.'.join(['1'] * (POLICY.MAX_VERSION_COMPONENTS + 1)),
                    '21.' + '1' * (POLICY.MAX_VERSION_COMPONENT_DIGITS + 1))
        for version in versions:
            with self.subTest(length=len(version)), self.assertRaises(ValueError):
                POLICY.numeric_version(version)
        maximum = '.'.join(['1'] * POLICY.MAX_VERSION_COMPONENTS)
        self.assertEqual(POLICY.MAX_VERSION_COMPONENTS, len(POLICY.numeric_version(maximum)))

    def test_variable_length_comparison_orders_absent_positions_numerically(self):
        cases = (('21.0.13', '21.0.13.0.2', True),
                 ('21.0.13.0.2', '21.0.13', False),
                 ('21.0.13.1', '21.0.13.0.2', False),
                 ('21.0.9', '21.0.10', True),
                 ('21.0.13', '21.0.13', True),
                 ('21.0.13.0.2', '21.0.13.0.2.1', True))
        for current, maximum, expected in cases:
            with self.subTest(current=current, maximum=maximum):
                self.assertEqual(expected, POLICY.version_at_most(
                    POLICY.numeric_version(current), POLICY.numeric_version(maximum)))

    def test_existing_canonical_four_component_comparisons_are_unchanged(self):
        versions = ('8', '11.0.32.1', '17.0.21', '21.0.1', '21.0.12.1', '21.0.13', '25.0.5', '27')
        def old(value):
            parts = tuple(map(int, value.split('.')))
            return parts + (0,) * (4 - len(parts))
        for current in versions:
            for maximum in versions:
                with self.subTest(current=current, maximum=maximum):
                    self.assertEqual(old(current) <= old(maximum), POLICY.version_at_most(
                        POLICY.numeric_version(current), POLICY.numeric_version(maximum)))

    def test_five_component_advisory_still_blocks_high_and_critical(self):
        for score, severity in ((7.0, 'HIGH'), (9.1, 'CRITICAL')):
            vdr = self.vdr(bound='21.0.13.0.2', score=score)
            for version in ('21.0.13', '21.0.13.0.1', '21.0.13.0.2'):
                with self.subTest(score=score, version=version):
                    self.assertEqual(severity, POLICY.jdk_findings(vdr, version)[0]['severity'])
            self.assertEqual([], POLICY.jdk_findings(vdr, '21.0.13.0.3'))
            self.assertEqual([], POLICY.jdk_findings(vdr, '25.0.1'))

    def test_invalid_bound_in_another_feature_cannot_bypass_validation(self):
        for bound in ('27.0.1+1', '27.00.1', '27.' + '1' * 257):
            with self.subTest(bound=bound), self.assertRaises(ValueError):
                POLICY.jdk_findings(self.vdr(bound=bound), '21.0.13')

    def test_oversized_ranges_and_legacy_bounds_fail_closed(self):
        for bound in ('8u' + '1' * 257, '8u' + '1' * 10,
                      '|'.join(['21.0.13'] * (POLICY.MAX_AFFECTED_BOUNDS + 1)),
                      '1' * POLICY.MAX_AFFECTED_RANGE_LENGTH):
            with self.subTest(length=len(bound)), self.assertRaises(ValueError):
                POLICY.jdk_findings(self.vdr(bound=bound), '21.0.13')

    def test_five_component_duplicate_retains_maximum_severity_and_conflicts_fail(self):
        vdr = self.vdr(bound='21.0.13.0.2', score=3.1)
        record = vdr['vulnerabilities'][0]
        record['description'] = 'The same synthetic advisory'
        duplicate = copy.deepcopy(record)
        duplicate['affects'][0].pop('versions')
        duplicate['ratings'][0]['score'] = 9.1
        vdr['vulnerabilities'].append(duplicate)
        self.assertEqual('CRITICAL', POLICY.jdk_findings(vdr, '21.0.13')[0]['severity'])
        duplicate['description'] = 'Different advisory'
        with self.assertRaisesRegex(ValueError, 'Conflicting incomplete JDK advisory'):
            POLICY.jdk_findings(vdr, '21.0.13')

    def test_additional_unresolved_findings_cannot_become_a_clean_result(self):
        vdr = self.vdr(bound='21.0.13.0.2', score=9.1)
        extra = copy.deepcopy(vdr['vulnerabilities'][0])
        extra['id'] = 'CVE-2026-23456'
        extra['ratings'][0]['score'] = 7.5
        vdr['vulnerabilities'].append(extra)
        self.assertEqual({'CVE-2026-12345', 'CVE-2026-23456'},
                         {r['id'] for r in POLICY.jdk_findings(vdr, '21.0.13')})


class BuildProvenanceTest(unittest.TestCase):
    def document(self):
        digest = 'a' * 64
        return {'containerimage.config.digest': 'sha256:image', 'buildx.build.provenance': {
            'buildType': 'https://mobyproject.org/buildkit@v1',
            'invocation': {'environment': {'platform': 'linux/amd64'},
                           'configSource': {'entryPoint': 'Dockerfile'},
                           'parameters': {'args': {'target': 'builder'}}},
            'materials': [{'uri': 'pkg:docker/eclipse-temurin@21-jdk-jammy?platform=linux%2Famd64',
                           'digest': {'sha256': digest}}],
            'buildConfig': {'llbDefinition': [{'op': {'Op': {'source': {
                'identifier': 'docker-image://docker.io/library/eclipse-temurin:21-jdk-jammy@sha256:' + digest,
                'attrs': {'image.resolvemode': 'pull'}}}}}]}}}

    def test_exact_base_target_platform_and_fresh_pull_are_required(self):
        document = self.document()
        self.assertEqual({'21-jdk-jammy': 'sha256:' + 'a' * 64},
                         POLICY.build_provenance(document, 'sha256:image', True))
        document['buildx.build.provenance']['buildConfig']['llbDefinition'][0]['op']['Op']['source']['attrs']['image.resolvemode'] = 'default'
        with self.assertRaises(ValueError):
            POLICY.build_provenance(document, 'sha256:image', True)
        with self.assertRaises(ValueError):
            POLICY.build_provenance(self.document(), 'sha256:other', True)

    def test_native_descriptor_requires_original_metadata_before_config_provenance(self):
        import io
        import tarfile
        import tempfile
        native_id = 'sha256:22a761becced308c3ef0e30f3a73ca236012b1f02a9109ddb2d2f418dd91a8ff'
        config_id = 'sha256:5069b87377ce91b47890d84793e8f68efe42e927f0b423fe958b7c428ef30379'
        with tarfile.open(ROOT / 'scripts/tests/fixtures/docker-identity/docker29-image.tar.gz') as archive:
            _, _, _, metadata = POLICY.IDENTITY.configuration_metadata(archive, native_id)
        with tempfile.TemporaryDirectory() as temporary:
            proof = Path(temporary) / 'identity.tar'
            with tarfile.open(proof, 'w') as retained:
                for name, raw in metadata.items():
                    member = tarfile.TarInfo(name)
                    member.size = len(raw)
                    retained.addfile(member, io.BytesIO(raw))
            document = self.document()
            document['containerimage.config.digest'] = config_id
            # The former native-ID/config-ID comparison fails on real Docker 29 bytes.
            with self.assertRaises(ValueError):
                POLICY.build_provenance(document, native_id, True)
            observed = {'Id': native_id, 'Os': 'linux', 'Architecture': 'amd64'}
            actual, bases = POLICY.image_provenance(document, observed, proof, True)
            self.assertEqual(config_id, actual)
            self.assertEqual({'21-jdk-jammy': 'sha256:' + 'a' * 64}, bases)
            document['containerimage.config.digest'] = 'sha256:' + '0' * 64
            with self.assertRaises(ValueError):
                POLICY.image_provenance(document, observed, proof, True)
            with self.assertRaises(ValueError):
                POLICY.image_provenance(self.document(), {**observed, 'Id': 'sha256:' + '0' * 64}, proof, True)


class BuilderPublisherIdentityTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        fixture = ROOT / 'scripts/tests/fixtures/buildkit-metadata/ci1290.tar.gz'
        self.assertEqual('f0a696cf28c94dc1638d6b518d805c50625e1eb64b8a713b5dc51e68054ab210',
                         hashlib.sha256(fixture.read_bytes()).hexdigest())
        with tarfile.open(fixture) as saved:
            expected = {f'{name}-{suffix}' for name in ('builder', 'app')
                        for suffix in ('build.json', 'image.json', 'identity.tar')}
            self.assertEqual(expected, {m.name for m in saved})
            for member in saved.getmembers():
                self.assertTrue(member.isfile())
                (self.root / member.name).write_bytes(saved.extractfile(member).read())

    def inputs(self, name='builder'):
        return (POLICY.read_json(self.root / f'{name}-build.json'),
                POLICY.read_json(self.root / f'{name}-image.json')[0],
                self.root / f'{name}-identity.tar')

    def validate(self, name='builder'):
        return POLICY.image_provenance(*self.inputs(name), name == 'builder')

    def write_proof(self, files):
        path = self.root / 'changed.tar'
        with tarfile.open(path, 'w') as saved:
            for name, data in files.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                saved.addfile(member, io.BytesIO(data))
        return path

    def proof_files(self, path):
        with tarfile.open(path) as saved:
            return {m.name: saved.extractfile(m).read() for m in saved if m.isfile()}

    def test_actual_ci1290_builder_and_runtime_descriptor_only_publication(self):
        expected = {'builder': 'sha256:df149d15bf89d247d666287f385251902156ddd8527cb10c780dc32fcd80139c',
                    'app': 'sha256:dee40abb5301270b2282c34658db668a88d6cff1f78c575f325dbfab16b8fe1d'}
        for name, config in expected.items():
            with self.subTest(name=name):
                document, observed, proof = self.inputs(name)
                self.assertNotIn('containerimage.config.digest', document)
                self.assertNotEqual(config, observed['Id'])
                actual, bases = self.validate(name)
                self.assertEqual(config, actual)
                self.assertIn('21-jdk-jammy', bases)

    def test_existing_configuration_only_and_agreeing_dual_publication(self):
        for name in ('builder', 'app'):
            document, observed, proof = self.inputs(name)
            config = POLICY.IDENTITY.configuration_evidence(proof, observed['Id'])
            document['containerimage.config.digest'] = config
            with self.subTest(name=name, form='dual'):
                self.assertEqual(config, POLICY.image_provenance(document, observed, proof, name == 'builder')[0])
            document.pop('containerimage.descriptor')
            document.pop('containerimage.digest')
            with self.subTest(name=name, form='configuration'):
                self.assertEqual(config, POLICY.image_provenance(document, observed, proof, name == 'builder')[0])

    def test_classic_configuration_publication_still_requires_original_bytes(self):
        config = 'sha256:5069b87377ce91b47890d84793e8f68efe42e927f0b423fe958b7c428ef30379'
        fixture = ROOT / 'scripts/tests/fixtures/docker-identity/docker29-image.tar.gz'
        with tarfile.open(fixture) as saved:
            _, _, _, metadata = POLICY.IDENTITY.configuration_metadata(saved, config)
        proof = self.write_proof(metadata)
        document = BuildProvenanceTest().document()
        document['containerimage.config.digest'] = config
        document['containerimage.digest'] = config
        observed = {'Id': config, 'Os': 'linux', 'Architecture': 'amd64'}
        self.assertEqual(config, POLICY.image_provenance(document, observed, proof, True)[0])
        document['containerimage.digest'] = 'sha256:' + '0' * 64
        with self.assertRaises(ValueError):
            POLICY.image_provenance(document, observed, proof, True)

    def test_conflicting_configuration_cannot_fall_back_to_a_correct_descriptor(self):
        for name in ('builder', 'app'):
            for wrong in (None, '', 'sha256:' + '0' * 64):
                document, observed, proof = self.inputs(name)
                document['containerimage.config.digest'] = wrong
                with self.subTest(name=name, value=wrong), self.assertRaises(ValueError):
                    POLICY.image_provenance(document, observed, proof, name == 'builder')

    def test_missing_or_malformed_publisher_authority_fails_closed(self):
        document, observed, proof = self.inputs()
        for change in ('descriptor', 'all', None, {}, []):
            changed = copy.deepcopy(document)
            if change in ('descriptor', 'all'):
                changed.pop('containerimage.descriptor')
                if change == 'all':
                    changed.pop('containerimage.digest')
            else:
                changed['containerimage.descriptor'] = change
                changed['containerimage.config.digest'] = POLICY.IDENTITY.configuration_evidence(proof, observed['Id'])
            with self.subTest(change=change), self.assertRaises(ValueError):
                POLICY.image_provenance(changed, observed, proof, True)

    def test_descriptor_digest_media_type_size_and_conflicting_digest_are_checked(self):
        document, observed, proof = self.inputs()
        changes = [('digest', 'sha256:' + '0' * 64), ('mediaType', 'application/vnd.oci.image.config.v1+json'),
                   ('size', 1), ('size', True), ('size', 856.0), ('size', -1)]
        for key, value in changes:
            for dual in (False, True):
                changed = copy.deepcopy(document)
                changed['containerimage.descriptor'][key] = value
                if dual:
                    changed['containerimage.config.digest'] = POLICY.IDENTITY.configuration_evidence(proof, observed['Id'])
                with self.subTest(key=key, value=value, dual=dual), self.assertRaises(ValueError):
                    POLICY.image_provenance(changed, observed, proof, True)
        document['containerimage.digest'] = 'sha256:' + '0' * 64
        with self.assertRaises(ValueError):
            POLICY.image_provenance(document, observed, proof, True)

    def test_optional_publisher_size_uses_the_original_descriptor_bytes(self):
        document, observed, proof = self.inputs()
        document['containerimage.descriptor'].pop('size')
        self.assertEqual('sha256:df149d15bf89d247d666287f385251902156ddd8527cb10c780dc32fcd80139c',
                         POLICY.image_provenance(document, observed, proof, True)[0])

    def test_verified_descriptor_authority_does_not_require_redundant_digest(self):
        document, observed, proof = self.inputs()
        document.pop('containerimage.digest')
        self.assertEqual('sha256:df149d15bf89d247d666287f385251902156ddd8527cb10c780dc32fcd80139c',
                         POLICY.image_provenance(document, observed, proof, True)[0])

    def test_unreviewed_descriptor_fields_fail_closed(self):
        document, observed, proof = self.inputs()
        document['containerimage.descriptor']['platform'] = {'os': 'windows', 'architecture': 'amd64'}
        with self.assertRaises(ValueError):
            POLICY.image_provenance(document, observed, proof, True)

    def test_configuration_digest_is_not_a_descriptor_only_authority(self):
        document, observed, proof = self.inputs()
        config = POLICY.IDENTITY.configuration_evidence(proof, observed['Id'])
        document['containerimage.digest'] = config
        document['containerimage.descriptor']['digest'] = config
        with self.assertRaises(ValueError):
            POLICY.image_provenance(document, observed, proof, True)

    def test_missing_stale_or_wrong_image_original_evidence_fails(self):
        document, observed, proof = self.inputs()
        for path in (self.root / 'missing.tar', self.inputs('app')[2], self.write_proof({})):
            with self.subTest(proof=path), self.assertRaises((ValueError, OSError)):
                POLICY.image_provenance(document, observed, path, True)
        with self.assertRaises(ValueError):
            POLICY.image_provenance(document, {**observed, 'Id': 'sha256:' + '0' * 64}, proof, True)

    def test_original_index_manifest_configuration_and_layer_descriptor_tampering_fails(self):
        document, observed, proof = self.inputs()
        files = self.proof_files(proof)
        with tarfile.open(proof) as saved:
            _, config, manifest, _ = POLICY.IDENTITY.configuration_metadata(saved, observed['Id'])
        selected = ['blobs/sha256/' + observed['Id'].split(':')[1],
                    'blobs/sha256/' + manifest['config']['digest'].split(':')[1],
                    next(n for n, raw in files.items() if n.startswith('blobs/')
                         and POLICY.IDENTITY.image_json(raw) == manifest)]
        for name in selected:
            changed = dict(files)
            changed[name] += b' '
            with self.subTest(member=name), self.assertRaises(ValueError):
                POLICY.image_provenance(document, observed, self.write_proof(changed), True)
        changed = dict(files)
        value = copy.deepcopy(manifest)
        value['layers'][0]['digest'] = 'sha256:' + '0' * 64
        changed[selected[-1]] = json.dumps(value).encode()
        with self.assertRaises(ValueError):
            POLICY.image_provenance(document, observed, self.write_proof(changed), True)

    def test_self_consistent_but_ambiguous_platform_index_fails(self):
        document, observed, proof = self.inputs()
        files = self.proof_files(proof)
        old_name = 'blobs/sha256/' + observed['Id'].split(':')[1]
        index = POLICY.IDENTITY.image_json(files.pop(old_name))
        platform = next(d for d in index['manifests'] if d.get('platform', {}).get('os') == 'linux')
        index['manifests'].append(copy.deepcopy(platform))
        raw = json.dumps(index).encode()
        new_id = 'sha256:' + hashlib.sha256(raw).hexdigest()
        outer = POLICY.IDENTITY.image_json(files['index.json'])
        next(d for d in outer['manifests'] if d['digest'] == observed['Id']).update(digest=new_id, size=len(raw))
        files['index.json'] = json.dumps(outer).encode()
        files['blobs/sha256/' + new_id.split(':')[1]] = raw
        document['containerimage.descriptor'].update(digest=new_id, size=len(raw))
        document['containerimage.digest'] = new_id
        with self.assertRaisesRegex(ValueError, 'ambiguous linux/amd64'):
            POLICY.image_provenance(document, {**observed, 'Id': new_id}, self.write_proof(files), True)

    def test_wrong_platform_target_or_base_is_rejected(self):
        document, observed, proof = self.inputs()
        for changed in ({**observed, 'Os': 'windows'}, {**observed, 'Architecture': 'arm64'}):
            with self.subTest(observed=changed), self.assertRaises(ValueError):
                POLICY.image_provenance(document, changed, proof, True)
        with self.assertRaises(ValueError):
            POLICY.image_provenance(document, observed, proof, False)
        next(m for m in document['buildx.build.provenance']['materials']
             if '21-jdk-jammy' in m['uri'])['uri'] = 'pkg:docker/unreviewed@base'
        with self.assertRaises(ValueError):
            POLICY.image_provenance(document, observed, proof, True)

    def test_individually_valid_but_different_builder_and_runtime_bases_fail(self):
        document, _, _ = self.inputs('app')
        provenance = document['buildx.build.provenance']
        material = next(m for m in provenance['materials'] if '21-jdk-jammy' in m['uri'])
        old = material['digest']['sha256']
        material['digest']['sha256'] = '0' * 64
        for entry in provenance['buildConfig']['llbDefinition']:
            source = entry.get('op', {}).get('Op', {}).get('source')
            if source and '21-jdk-jammy@sha256:' + old in source.get('identifier', ''):
                source['identifier'] = source['identifier'].replace(old, '0' * 64)
        (self.root / 'app-build.json').write_text(json.dumps(document))
        for name in ('trivy-raw.json', 'builder.cdx.json'):
            (self.root / name).write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Builder base changed'):
            POLICY.evaluate(self.root)

    def test_full_layer_bytes_remain_checked_by_the_original_export_verifier(self):
        fixture = ROOT / 'scripts/tests/fixtures/docker-identity/docker29-image.tar.gz'
        files = self.proof_files(fixture)
        layer = json.loads(files['manifest.json'])[0]['Layers'][0]
        files[layer] += b'changed'
        with tarfile.open(self.write_proof(files)) as changed, self.assertRaises(ValueError):
            POLICY.IDENTITY.saved_configuration(changed,
                'sha256:22a761becced308c3ef0e30f3a73ca236012b1f02a9109ddb2d2f418dd91a8ff')

    def test_stale_original_source_head_fails_before_package_acceptance(self):
        (self.root / 'trivy-raw.json').write_text('{}')
        (self.root / 'builder.cdx.json').write_text('{}')
        (self.root / 'source-sha.txt').write_text('a' * 40)
        with patch.object(POLICY.subprocess, 'check_output', return_value='b' * 40), \
                self.assertRaisesRegex(ValueError, 'stale exact source'):
            POLICY.evaluate(self.root)

    def test_package_reports_use_the_original_verified_native_image_id(self):
        for name in ('trivy-raw.json', 'builder.cdx.json'):
            (self.root / name).write_text('{}')
        (self.root / 'builder-dpkg.tsv').write_text('unused')
        for name in ('scanner-exit-status.txt', 'sbom-exit-status.txt', 'database-exit-status.txt'):
            (self.root / name).write_text('0')
        (self.root / 'source-sha.txt').write_text('a' * 40)
        with patch.object(POLICY.subprocess, 'check_output', return_value='a' * 40), \
                patch.object(POLICY, 'dpkg_inventory', return_value=({}, {})), \
                patch.object(POLICY, 'validate_image', side_effect=RuntimeError('package boundary')) as validate, \
                self.assertRaisesRegex(RuntimeError, 'package boundary'):
            POLICY.evaluate(self.root)
        self.assertEqual(self.inputs()[1]['Id'], validate.call_args.args[3])
        self.assertNotEqual('sha256:df149d15bf89d247d666287f385251902156ddd8527cb10c780dc32fcd80139c',
                            validate.call_args.args[3])


class TemurinEvidenceFetchTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.directory = Path(temporary)
        self.api_url = 'https://api.github.com/repos/adoptium/temurin-vdr-generator/releases/latest'
        self.tag = 'temurin-vdr-06-10-2026-37483977503'
        self.name = self.tag + '.json'
        self.prefix = f'https://github.com/adoptium/temurin-vdr-generator/releases/download/{self.tag}/'
        self.cdn = 'https://release-assets.githubusercontent.com/fixture?signature=synthetic-signature'
        self.payload = json.dumps(TemurinAdvisoryPolicyTest().vdr()).encode()
        self.digest = hashlib.sha256(self.payload).hexdigest()
        self.manifest = f'{self.digest}  {self.name}\n'.encode()
        self.release = {'tag_name': self.tag, 'draft': False, 'prerelease': False, 'id': 12,
                        'published_at': '2026-10-06T15:02:09Z', 'immutable': False,
                        'assets': [
                            {'name': self.name, 'id': 34, 'browser_download_url': self.prefix + self.name,
                             'digest': 'sha256:' + self.digest},
                            {'name': self.tag + '.sha256', 'browser_download_url': self.prefix + self.tag + '.sha256',
                             'digest': 'sha256:' + hashlib.sha256(self.manifest).hexdigest()},
                        ]}
        self.enterContext(patch.object(sys, 'path', [str(ROOT / 'scripts'), *sys.path]))
        import github_api

        self.api = github_api
        self.sleep = self.enterContext(patch.object(self.api, 'sleep'))
        self.enterContext(patch.object(self.api, 'time', return_value=1_800_000_000))
        self.enterContext(patch.dict(os.environ, {'GH_TOKEN': TOKEN, 'GITHUB_TOKEN': TOKEN}))
        os.environ.pop('TEMURIN_VDR_GITHUB_TOKEN', None)
        self.enterContext(patch('urllib.request.getproxies', return_value={}))
        self.enterContext(patch('urllib.request.HTTPHandler.http_open', side_effect=AssertionError('unexpected HTTP')))
        self.https = self.enterContext(patch('urllib.request.HTTPSHandler.https_open'))

    def metadata(self, release=None):
        return response(data=json.dumps(self.release if release is None else release).encode(), url=self.api_url)

    def seed_stale_evidence(self):
        for filename in (*POLICY.VDR_FILES, 'policy-result.json'):
            (self.directory / filename).write_text('previous release or policy result')
        (self.directory / 'builder-javac.txt').write_text('builder diagnostics')

    def acquire(self, *replies):
        self.https.reset_mock()
        self.https.side_effect = replies
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', ['validate-builder-security.py', 'fetch-jdk', '--directory', str(self.directory)]), \
                redirect_stdout(out), redirect_stderr(err):
            status = POLICY.main()
        return status, out.getvalue(), err.getvalue()

    def assert_rejected(self, reason, *replies):
        self.seed_stale_evidence()
        status, out, err = self.acquire(*replies)
        self.assertEqual(2, status, err)
        self.assertEqual('', out)
        self.assertIn(reason, err)
        self.assertNotIn(TOKEN, err)
        self.assertNotIn('synthetic-signature', err)
        self.assertEqual(['builder-javac.txt'], sorted(p.name for p in self.directory.iterdir()))

    def test_first_attempt_reuses_bounded_api_for_public_release_and_retains_verified_evidence(self):
        self.seed_stale_evidence()
        with patch.object(self.api, 'fetch_json', wraps=self.api.fetch_json) as fetch:
            status, out, err = self.acquire(self.metadata(), response(data=self.payload), response(data=self.manifest))
        self.assertEqual((0, ''), (status, err))
        fetch.assert_called_once_with(self.api_url, user_agent='enterprise-shop-builder-security', token=None)
        metadata, vdr, manifest = (call.args[0] for call in self.https.call_args_list)
        self.assertEqual([(self.api_url, 15), (self.prefix + self.name, 60), (self.prefix + self.tag + '.sha256', 60)],
                         [(request.full_url, request.timeout) for request in (metadata, vdr, manifest)])
        self.assertEqual('no-cache', metadata.get_header('Cache-control'))
        self.assertTrue(all(request.get_header('Authorization') is None for request in (metadata, vdr, manifest)))
        expected = {'repository': 'adoptium/temurin-vdr-generator', 'tag': self.tag, 'release_id': 12, 'asset_id': 34,
                    'url': self.prefix + self.name, 'published_at': self.release['published_at'],
                    'sha256': self.digest, 'upstream_immutable': False}
        self.assertEqual(expected, json.loads(out))
        self.assertEqual(expected, POLICY.read_json(self.directory / 'jdk-advisory-provenance.json'))
        self.assertEqual(self.payload, (self.directory / 'temurin-vdr.json').read_bytes())
        self.assertEqual(self.manifest, (self.directory / 'temurin-vdr.sha256').read_bytes())
        self.assertFalse((self.directory / 'policy-result.json').exists())
        self.sleep.assert_not_called()

    def test_metadata_recovers_from_transient_and_secondary_rate_limits_without_forwarding_token(self):
        os.environ['TEMURIN_VDR_GITHUB_TOKEN'] = TOKEN
        throttled = limited(403, 'You have exceeded a secondary rate limit.', {'Retry-After': '4'})
        redirect = response(302, headers={'Location': self.cdn})
        status, out, err = self.acquire(TimeoutError(), throttled, self.metadata(), redirect,
                                        response(data=self.payload, url=self.cdn), response(data=self.manifest))
        self.assertEqual((0, ''), (status, err))
        self.assertNotIn(TOKEN, out)
        self.assertNotIn('synthetic-signature', out)
        self.assertEqual([1, 4], [call.args[0] for call in self.sleep.call_args_list])
        requests = [call.args[0] for call in self.https.call_args_list]
        self.assertEqual([self.api_url] * 3 + [self.prefix + self.name, self.cdn, self.prefix + self.tag + '.sha256'],
                         [request.full_url for request in requests])
        self.assertEqual(['Bearer ' + TOKEN] * 3 + [None] * 3,
                         [request.get_header('Authorization') for request in requests])

    def test_metadata_retry_exhaustion_cannot_reuse_old_release_or_pass(self):
        self.assert_rejected('HTTP 503 after 3 attempts', response(503), response(503), response(503))
        self.assertEqual(3, self.https.call_count)
        self.assertEqual([1, 2], [call.args[0] for call in self.sleep.call_args_list])

    def test_terminal_metadata_failures_leave_only_unrelated_diagnostics(self):
        os.environ['TEMURIN_VDR_GITHUB_TOKEN'] = TOKEN
        cases = (
            ('returned HTTP 403', limited(403, 'Resource not accessible by integration ' + TOKEN,
                                          {'Retry-After': '2'})),
            ('exceeds the acquisition budget', limited(403, 'API rate limit exceeded',
                                                       {'X-RateLimit-Reset': '1800000100'})),
            ('unexpected redirect', response(302, headers={'Location': self.cdn})),
            ('invalid GitHub API JSON', response(data=b'{', url=self.api_url)),
            ('oversized GitHub API evidence', response(data=b' ' * (self.api.MAX_JSON_BYTES + 1), url=self.api_url)),
        )
        for reason, reply in cases:
            with self.subTest(reason=reason):
                self.assert_rejected(reason, reply)
                self.https.assert_called_once()
        self.sleep.assert_not_called()

    def test_unpublished_wrong_or_ambiguous_release_and_asset_metadata_stop_before_download(self):
        wrong_url = copy.deepcopy(self.release['assets'])
        wrong_url[1]['browser_download_url'] += '?unreviewed=true'
        cases = (
            ({'tag_name': 'other-release'}, 'Unexpected Temurin VDR release'),
            ({'draft': True}, 'Unpublished Temurin VDR'),
            ({'prerelease': True}, 'Unpublished Temurin VDR'),
            ({'assets': self.release['assets'][:1]}, 'Missing or duplicate Temurin VDR assets'),
            ({'assets': self.release['assets'] * 2}, 'Missing or duplicate Temurin VDR assets'),
            ({'assets': wrong_url}, 'Unexpected Temurin VDR asset authority'),
            ({'published_at': None}, 'Invalid Temurin VDR release metadata'),
        )
        for changes, reason in cases:
            with self.subTest(changes=changes):
                self.assert_rejected(reason, self.metadata(self.release | changes))
                self.https.assert_called_once()

    def test_bad_vendor_manifest_or_either_published_asset_digest_is_terminal(self):
        for content, reason in ((b'', 'Malformed vendor checksum manifest'),
                                (f'{self.digest}  other.json\n'.encode(), 'Malformed vendor checksum manifest'),
                                (f'{"0" * 64}  {self.name}\n'.encode(), 'Temurin VDR checksum mismatch')):
            with self.subTest(reason=reason, content=content):
                self.assert_rejected(reason, self.metadata(), response(data=self.payload), response(data=content))
                self.assertEqual(3, self.https.call_count)
        for index in range(2):
            with self.subTest(asset=index):
                release = copy.deepcopy(self.release)
                release['assets'][index]['digest'] = 'sha256:' + '0' * 64
                self.assert_rejected('GitHub asset digest mismatch', self.metadata(release),
                                     response(data=self.payload), response(data=self.manifest))
                self.assertEqual(3, self.https.call_count)

    def test_asset_transfer_errors_and_tls_failure_are_sanitized_and_never_retried(self):
        faults = (
            ('HTTP 404', response(404, reason=TOKEN)),
            ('timeout', URLError(TimeoutError(self.cdn))),
            ('TLS certificate verification failed', URLError(ssl.SSLCertVerificationError(TOKEN))),
            ('incomplete transfer', IncompleteRead(b'partial')),
        )
        for diagnostic, failure in faults:
            with self.subTest(diagnostic=diagnostic):
                self.assert_rejected(diagnostic, self.metadata(), response(data=self.payload), failure)
                self.assertEqual(3, self.https.call_count)
        self.sleep.assert_not_called()

    def test_asset_redirect_cannot_downgrade_use_a_mirror_or_follow_a_second_hop(self):
        for location in ('http://release-assets.githubusercontent.com/fixture', 'https://mirror.example/fixture',
                         'https://release-assets.githubusercontent.com@mirror.example/fixture', self.prefix + self.name):
            with self.subTest(location=location):
                self.assert_rejected('redirect rejected', self.metadata(), response(302, headers={'Location': location}))
                self.assertEqual(2, self.https.call_count)
        self.assert_rejected('redirect rejected', self.metadata(), response(302, headers={'Location': self.cdn}),
                             response(302, url=self.cdn, headers={'Location': self.cdn + '&second=1'}))
        self.assertEqual(3, self.https.call_count)

    def test_interrupted_publication_removes_partial_output_and_previous_success(self):
        self.seed_stale_evidence()
        replace = Path.replace

        def interrupt(staged, destination):
            if destination.name == 'jdk-advisory-provenance.json':
                raise KeyboardInterrupt
            return replace(staged, destination)

        with patch.object(Path, 'replace', interrupt), self.assertRaises(KeyboardInterrupt):
            self.acquire(self.metadata(), response(data=self.payload), response(data=self.manifest))
        self.assertEqual(['builder-javac.txt'], sorted(p.name for p in self.directory.iterdir()))

    def test_missing_builder_sbom_cannot_reuse_a_previous_policy_success(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / 'policy-result.json').write_text('{"blocked": []}')
            (directory / 'trivy-raw.json').write_text('{}')
            with self.assertRaises(FileNotFoundError):
                POLICY.evaluate(directory)
            self.assertFalse((directory / 'policy-result.json').exists())


class BuilderCiPolicyTest(unittest.TestCase):
    def setUp(self):
        self.workflow = (ROOT / '.github/workflows/ci.yml').read_text()
        self.job = self.workflow.split('  container-security:\n', 1)[1].split('  deploy-pages:\n', 1)[0]
        self.scanner = (ROOT / 'scripts/scan-docker-builder.sh').read_text()

    def test_scheduled_protected_master_and_pr_source_coverage_remain_readonly(self):
        self.assertIn('cron: "23 4 * * 1"', self.workflow)
        self.assertNotIn('    if:', self.job.split('    steps:', 1)[0])
        self.assertIn('ref: ${{ github.event.pull_request.head.sha || github.sha }}', self.job)
        self.assertIn('persist-credentials: false', self.job)
        for disallowed in ('contents: write', 'secrets.', 'pull_request_target', 'continue-on-error'):
            self.assertNotIn(disallowed, self.job)

    def test_vdr_token_is_scoped_to_the_readonly_fetch_step(self):
        fetch = self.job.split('- name: Retrieve Temurin JDK advisory evidence\n', 1)[1].split('\n      - ', 1)[0]
        self.assertEqual(fetch.strip(), 'env:\n          TEMURIN_VDR_GITHUB_TOKEN: ${{ github.token }}\n'
                         '        run: python scripts/validate-builder-security.py fetch-jdk')
        self.assertEqual(1, self.workflow.count('TEMURIN_VDR_GITHUB_TOKEN:'))
        self.assertNotIn('permissions:', self.job)

    def test_native_fresh_builder_target_and_separate_runtime_output_are_required(self):
        self.assertIn('docker buildx build --pull --platform linux/amd64 --target builder --load --tag enterprise-shop/builder:ci', self.job)
        self.assertIn('docker buildx build --pull --platform linux/amd64 --load --tag enterprise-shop/app:ci', self.job)
        self.assertIn('BUILDX_METADATA_PROVENANCE: max', self.job)
        for command in ('python scripts/validate-builder-security.py stages',
                        'bash scripts/record-docker-builder.sh', 'bash scripts/scan-docker-builder.sh',
                        'python scripts/validate-builder-security.py fetch-jdk',
                        'python scripts/validate-builder-security.py evidence'):
            self.assertIn(command, self.job)

    def test_raw_report_and_cyclonedx_are_uploaded_before_enforcement_even_on_failure(self):
        upload = self.job.split('- name: Upload builder security evidence', 1)[1].split('- name:', 1)[0]
        self.assertIn('if: always()', upload)
        self.assertIn('if-no-files-found: error', upload)
        self.assertIn('include-hidden-files: true', upload)
        self.assertLess(self.job.index('name: Upload builder security evidence'), self.job.index('validate-builder-security.py evidence'))
        self.assertIn('--format json --output /evidence/trivy-raw.json', self.scanner)
        self.assertIn('--format cyclonedx --output /evidence/builder.cdx.json', self.scanner)

    def test_pinned_trivy_same_database_and_unfiltered_separate_builder_policy(self):
        self.assertIn('TRIVY_IMAGE: local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7', self.job)
        self.assertIn('--list-all-pkgs --exit-code 0', self.scanner)
        self.assertIn('--ignorefile /dev/null', self.scanner)
        self.assertIn('image --download-db-only', self.scanner)
        self.assertIn('scanner-exit-status.txt', self.scanner)
        self.assertIn('sbom-exit-status.txt', self.scanner)
        self.assertIn('database-exit-status.txt', self.scanner)
        for disallowed in ('--ignore-unfixed', '.trivyignore', '--severity', '|| true'):
            self.assertNotIn(disallowed, self.scanner)


if __name__ == '__main__':
    unittest.main()
