import base64
import contextlib
import copy
import io
import importlib.util
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).parents[1] / 'build-tool-inventory.py'
SPEC = importlib.util.spec_from_file_location('build_tool_inventory', SCRIPT)
INVENTORY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INVENTORY)

PLEXUS_UTILS = 'org.codehaus.plexus:plexus-utils:jar::'
REVIEWED_PLEXUS_OVERRIDES = {
    'maven-clean-plugin': ('4.0.3', '4.3.0'),
    'maven-dependency-plugin': ('4.3.0', '4.0.3'),
    'maven-deploy-plugin': ('4.3.0', '4.0.3'),
    'maven-install-plugin': ('4.3.0', '4.0.3'),
    'maven-resources-plugin': ('4.3.0', '3.6.1'),
    'jacoco-maven-plugin': ('4.3.0', '3.6.1'),
    'spring-boot-maven-plugin': ('4.3.0', '3.6.1'),
}


class BuildToolInventoryTest(unittest.TestCase):
    def setUp(self):
        self.contract = INVENTORY.read_json(INVENTORY.CONTRACT)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)

    def stream(self, records):
        rows = [['begin', '2', 'verify'], *records, ['session', '0']]
        rows.append(['end', '2', str(len(rows))])
        path = self.directory / 'events.tsv'
        path.write_text('\n'.join('\t'.join(x) for x in rows) + '\n')
        return path

    def artifact(self):
        path = self.directory / 'opaque.jar'
        path.write_bytes(b'fixture')
        return path

    def processors(self, values):
        xml = '<annotationProcessorPaths>'
        for value in values:
            g, a, t, c, v = value.split(':')
            xml += f'<path><groupId>{g}</groupId><artifactId>{a}</artifactId><type>{t}</type><classifier>{c}</classifier><version>{v}</version></path>'
        xml += '</annotationProcessorPaths>'
        encoded = base64.b64encode(xml.encode()).decode()
        return [['processor-config', goal, encoded] for goal in ('compile', 'testCompile')]

    def test_current_contract_represents_effective_and_direct_plugin_roots(self):
        expected = {'maven-clean-plugin', 'maven-compiler-plugin', 'maven-deploy-plugin',
                    'maven-enforcer-plugin', 'maven-failsafe-plugin', 'maven-install-plugin',
                    'maven-jar-plugin', 'maven-resources-plugin', 'maven-site-plugin',
                    'maven-surefire-plugin', 'spring-boot-maven-plugin', 'jacoco-maven-plugin'}
        current = self.contract['inventory']
        self.assertEqual(expected, {x.split(':')[1] for x in current['model_plugins']})
        self.assertEqual(set(current['plugins']), set(current['model_plugins']) |
                         {'org.apache.maven.plugins:maven-dependency-plugin:3.11.0'})
        for root, graph in current['plugins'].items():
            g, a, v = root.split(':')
            self.assertIn(f'{g}:{a}:jar::{v}', graph['realm'])
            self.assertLessEqual(set(graph['realm']), set(graph['resolved']))

    def test_spring_boot_plugin_requires_coordinated_jackson_versions(self):
        root = 'org.springframework.boot:spring-boot-maven-plugin:4.2.0'
        versions = {
            'tools.jackson.core:jackson-core': ('3.3.0', '3.2.4'),
            'tools.jackson.core:jackson-databind': ('3.3.0', '3.2.4'),
            'com.fasterxml.jackson.core:jackson-annotations': ('2.23', '2.22'),
        }
        expected = [f'{artifact}:jar::{reviewed}' for artifact, (reviewed, _) in versions.items()]
        for kind in ('resolved', 'realm'):
            graph = self.contract['inventory']['plugins'][root][kind]
            self.assertCountEqual(expected, [value for value in graph if value.split(':')[1].startswith('jackson-')])
            for artifact, (reviewed, superseded) in versions.items():
                changed = copy.deepcopy(self.contract['inventory'])
                index = graph.index(f'{artifact}:jar::{reviewed}')
                changed['plugins'][root][kind][index] = f'{artifact}:jar::{superseded}'
                with self.subTest(kind=kind, artifact=artifact), self.assertRaisesRegex(ValueError, 'graph changed'):
                    INVENTORY.validate_inventory(changed, self.contract)

    def test_required_processors_and_every_resolved_processor_component_are_owned(self):
        current = self.contract['inventory']
        self.assertEqual({'org.mapstruct:mapstruct-processor:jar::1.6.3',
                          'org.hibernate.orm:hibernate-processor:jar::7.4.18.Final'},
                         INVENTORY.REQUIRED_PROCESSORS)
        self.assertLessEqual(INVENTORY.REQUIRED_PROCESSORS, set(current['processor_roots']))
        self.assertLessEqual(set(current['processor_roots']), set(current['processors']))
        self.assertLessEqual(set(current['processors']), set(current['components']))
        self.assertEqual(INVENTORY.REQUIRED_PROCESSORS,
                         INVENTORY.processor_roots(self.processors(INVENTORY.REQUIRED_PROCESSORS)))

    def test_beanutils_remediation_is_owned_in_both_realms(self):
        current = self.contract['inventory']
        for name in ('maven-site-plugin', 'maven-dependency-plugin'):
            roots = [k for k in current['plugins'] if k.split(':')[1] == name]
            self.assertEqual(1, len(roots))
            self.assertIn('commons-beanutils:commons-beanutils:jar::1.11.0',
                          current['plugins'][roots[0]]['realm'])
        self.assertFalse(any(x.startswith('commons-beanutils:commons-beanutils:')
                             and x.endswith(':1.9.4') for x in current['components']))

    def test_plexus_utils_overrides_match_reviewed_resolution_and_realms(self):
        namespace = {'m': 'http://maven.apache.org/POM/4.0.0'}
        pom = ET.parse(INVENTORY.ROOT / 'pom.xml')
        overrides = {}
        for plugin in pom.findall('m:build/m:pluginManagement/m:plugins/m:plugin', namespace):
            for dependency in plugin.findall('m:dependencies/m:dependency', namespace):
                if (dependency.findtext('m:groupId', namespaces=namespace) == 'org.codehaus.plexus'
                        and dependency.findtext('m:artifactId', namespaces=namespace) == 'plexus-utils'):
                    name = plugin.findtext('m:artifactId', namespaces=namespace)
                    self.assertNotIn(name, overrides)
                    overrides[name] = dependency.findtext('m:version', namespaces=namespace)
        self.assertEqual({name: versions[0] for name, versions in REVIEWED_PLEXUS_OVERRIDES.items()},
                         overrides)
        expected = {**overrides, 'maven-compiler-plugin': '4.0.3', 'maven-enforcer-plugin': '4.0.3',
                    'maven-jar-plugin': '4.0.3', 'maven-site-plugin': '4.0.3'}
        inventory = self.contract['inventory']
        for kind in ('resolved', 'realm'):
            actual = {root.split(':')[1]: [item for item in graph[kind] if item.startswith(PLEXUS_UTILS)]
                      for root, graph in inventory['plugins'].items()}
            self.assertEqual({name: [PLEXUS_UTILS + version] for name, version in expected.items()},
                             {name: members for name, members in actual.items() if members})
        self.assertCountEqual([PLEXUS_UTILS + version for version in ('4.0.3', '4.3.0', '3.7.0')],
                              [item for item in inventory['components'] if item.startswith(PLEXUS_UTILS)])

    def test_docker_execution_rejects_unreviewed_dependency_plugin_versions(self):
        for version in ('3.10.0', '3.12.0'):
            direct = {f'org.apache.maven.plugins:maven-dependency-plugin:{version}':
                      {'resolved': set(), 'realm': set()}}
            with self.subTest(version=version), \
                    patch.object(INVENTORY, 'evidence', return_value=([], {})), \
                    patch.object(INVENTORY, 'realm_graphs', side_effect=[{}, {}, {}, direct]), \
                    self.assertRaisesRegex(ValueError, 'Missing Docker direct plugin'):
                INVENTORY.collect(self.directory, self.contract)

    def test_unreviewed_plexus_utils_override_is_rejected_for_each_owner(self):
        inventory = self.contract['inventory']
        roots = {root.split(':')[1]: root for root in inventory['plugins']}
        for name, (reviewed, superseded_or_incompatible) in REVIEWED_PLEXUS_OVERRIDES.items():
            root = roots[name]
            for kind in ('resolved', 'realm'):
                for version in (superseded_or_incompatible, '4.2.0'):
                    changed = copy.deepcopy(inventory)
                    members = changed['plugins'][root][kind]
                    members[members.index(PLEXUS_UTILS + reviewed)] = PLEXUS_UTILS + version
                    with self.subTest(root=root, kind=kind, version=version), \
                            self.assertRaisesRegex(ValueError, 'graph changed'):
                        INVENTORY.validate_inventory(changed, self.contract)

    def test_optional_plexus_xml_upgrade_cannot_silently_change_the_transitive_graph(self):
        root = 'org.apache.maven.plugins:maven-dependency-plugin:3.11.0'
        for kind in ('resolved', 'realm'):
            changed = copy.deepcopy(self.contract['inventory'])
            graph = changed['plugins'][root][kind]
            graph[graph.index('org.codehaus.plexus:plexus-xml:jar::3.0.1')] = \
                'org.codehaus.plexus:plexus-xml:jar::3.1.1'
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'graph changed'):
                INVENTORY.validate_inventory(changed, self.contract)

    def test_new_plugin_requires_reviewed_inventory_change(self):
        changed = copy.deepcopy(self.contract['inventory'])
        root = 'example:new-plugin:1'
        changed['model_plugins'].append(root)
        changed['plugins'][root] = {'resolved': ['example:new-plugin:jar::1'],
                                    'realm': ['example:new-plugin:jar::1']}
        with self.assertRaisesRegex(ValueError, 'graph changed'):
            INVENTORY.validate_inventory(changed, self.contract)

    def test_new_processor_requires_reviewed_inventory_change(self):
        changed = copy.deepcopy(self.contract['inventory'])
        value = 'example:new-processor:jar::1'
        for key in ('processor_roots', 'processors', 'components'):
            changed[key].append(value)
        with self.assertRaisesRegex(ValueError, 'graph changed'):
            INVENTORY.validate_inventory(changed, self.contract)

    def test_removing_either_processor_fails_before_scanning(self):
        for missing in INVENTORY.REQUIRED_PROCESSORS:
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, 'Required processor absent'):
                INVENTORY.processor_roots(self.processors(INVENTORY.REQUIRED_PROCESSORS - {missing}))

    def test_unreviewed_hibernate_processor_version_fails_in_both_compiler_executions(self):
        intended = 'org.hibernate.orm:hibernate-processor:jar::7.4.18.Final'
        for version in ('7.4.13.Final', '7.4.17.Final', '7.4.19.Final'):
            changed = INVENTORY.REQUIRED_PROCESSORS - {intended} | {
                f'org.hibernate.orm:hibernate-processor:jar::{version}'}
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, 'Required processor absent'):
                INVENTORY.processor_roots(self.processors(changed))

    def test_missing_or_inconsistent_compiler_processor_executions_fail(self):
        rows = self.processors(INVENTORY.REQUIRED_PROCESSORS)
        for goal in ('compile', 'testCompile'):
            with self.subTest(missing=goal), self.assertRaisesRegex(ValueError, 'Missing compiler executions'):
                INVENTORY.processor_roots([row for row in rows if row[1] != goal])
            changed = self.processors(INVENTORY.REQUIRED_PROCESSORS | {'example:processor:jar::1'})
            inconsistent = [row for row in rows if row[1] != goal] + [row for row in changed if row[1] == goal]
            with self.subTest(changed=goal), self.assertRaisesRegex(ValueError, 'Required processor absent'):
                INVENTORY.processor_roots(inconsistent)

    def test_changed_transitive_and_removed_expected_component_fail(self):
        for key in ('components', 'processors', 'agents'):
            changed = copy.deepcopy(self.contract['inventory'])
            changed[key].pop()
            with self.subTest(key=key), self.assertRaises(ValueError):
                INVENTORY.validate_inventory(changed, self.contract)

    def test_changed_hibernate_processor_transitive_requires_review(self):
        changed = copy.deepcopy(self.contract['inventory'])
        intended = 'org.hibernate.orm:hibernate-core:jar::7.4.18.Final'
        unreviewed = 'org.hibernate.orm:hibernate-core:jar::7.4.17.Final'
        for key in ('processors', 'components'):
            self.assertIn(intended, changed[key])
            changed[key] = [unreviewed if value == intended else value for value in changed[key]]
        with self.assertRaisesRegex(ValueError, 'graph changed'):
            INVENTORY.validate_inventory(changed, self.contract)

    def test_failed_empty_or_truncated_resolution_stream_fails(self):
        path = self.artifact()
        complete = self.stream([['artifact', 'example', 'library', 'jar', '', '1', str(path)]])
        text = complete.read_text()
        for malformed in ('', text.rsplit('end', 1)[0], text.replace('session\t0', 'session\t1'),
                          text.replace('artifact\texample', 'artifact\texample\textra')):
            complete.write_text(malformed)
            with self.subTest(input=malformed[:30]), self.assertRaises(ValueError):
                INVENTORY.evidence(complete, 'verify')

    def test_resolution_metadata_is_authoritative_even_with_opaque_filename(self):
        path = self.artifact()
        stream = self.stream([['artifact', 'example', 'library', 'jar', 'tests', '2', str(path)]])
        _, artifacts = INVENTORY.evidence(stream, 'verify')
        self.assertEqual('example:library:jar:tests:2', artifacts[str(path)])

    def test_conflicting_metadata_for_same_file_fails(self):
        path = self.artifact()
        stream = self.stream([['artifact', 'example', 'library', 'jar', '', '1', str(path)],
                              ['artifact', 'example', 'other', 'jar', '', '1', str(path)]])
        with self.assertRaisesRegex(ValueError, 'Ambiguous artifact'):
            INVENTORY.evidence(stream, 'verify')

    def test_plugin_url_without_resolution_identity_fails(self):
        path = self.artifact()
        rows = [['configured', 'example:plugin:1'],
                ['configured-url', 'example:plugin:1', path.as_uri()]]
        with self.assertRaisesRegex(ValueError, 'resolver identity'):
            INVENTORY.realm_graphs(rows, {}, 'configured')

    def test_malformed_processor_resolution_configuration_fails(self):
        for text in ('not-base64', base64.b64encode(b'<annotationProcessorPaths>').decode(),
                     base64.b64encode(b'<annotationProcessorPaths/>').decode()):
            with self.subTest(text=text), self.assertRaises((ValueError, INVENTORY.ET.ParseError)):
                INVENTORY.processor_roots([['processor-config', 'compile', text]])

    def test_unresolved_processor_version_cannot_be_inferred(self):
        values = INVENTORY.REQUIRED_PROCESSORS | {'example:processor:jar::${version}'}
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            INVENTORY.processor_roots(self.processors(values))

    def test_current_cyclonedx_is_deterministic_and_has_unique_purls(self):
        document = INVENTORY.bom(self.contract['inventory'])
        INVENTORY.validate_bom(document, self.contract)
        self.assertEqual(document, INVENTORY.bom(copy.deepcopy(self.contract['inventory'])))
        self.assertEqual('enterprise-shop-build-tools', document['metadata']['component']['name'])
        self.assertEqual(len(document['components']), len({x['purl'] for x in document['components']}))

    def test_incomplete_wrong_root_and_duplicate_cyclonedx_fail(self):
        for mutation in ('remove', 'root', 'duplicate', 'beanutils'):
            document = INVENTORY.bom(self.contract['inventory'])
            if mutation == 'remove':
                document['components'].pop()
            elif mutation == 'root':
                document['metadata']['component']['name'] = 'application-image'
            elif mutation == 'duplicate':
                document['components'].append(document['components'][0])
            else:
                item = next(x for x in document['components'] if x['name'] == 'commons-beanutils')
                item['version'] = '1.9.4'
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                INVENTORY.validate_bom(document, self.contract)

    def test_malformed_and_duplicate_key_json_fail(self):
        path = self.directory / 'input.json'
        for text in ('', '{', '{"components":[],"components":[]}'):
            path.write_text(text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                INVENTORY.read_json(path)

    def test_cyclonedx_numeric_version_rejects_boolean_and_float(self):
        for value in (True, 1.0):
            document = INVENTORY.bom(self.contract['inventory'])
            document['version'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                INVENTORY.validate_bom(document, self.contract)

    def test_classifiers_and_types_are_explicit(self):
        self.assertEqual('pkg:maven/org.jacoco/org.jacoco.agent@0.8.15?classifier=runtime&type=jar',
                         INVENTORY.purl('org.jacoco:org.jacoco.agent:jar:runtime:0.8.15'))
        with self.assertRaises(ValueError):
            INVENTORY.purl('example:executable:zip::1')

    def test_maven_distribution_package_has_reviewed_pom_identity(self):
        self.assertEqual(INVENTORY.DISTRIBUTION_PACKAGE,
                         self.contract['distribution_package']['coordinate'])
        document = INVENTORY.bom(self.contract['inventory'])
        items = [x for x in document['components'] if x['name'] == 'apache-maven']
        self.assertEqual(1, len(items))
        self.assertEqual('application', items[0]['type'])
        self.assertEqual('pkg:maven/org.apache.maven/apache-maven@3.10.3?type=pom', items[0]['purl'])
        with self.assertRaises(ValueError):
            INVENTORY.purl('example:unreviewed:pom::1')

    def test_maven_inventory_label_matches_reviewed_distribution_version(self):
        version = self.contract['distribution_package']['coordinate'].rsplit(':', 1)[1]
        self.assertEqual(version, self.contract['maven'])

    def test_distribution_unknown_changed_and_missing_artifacts_fail(self):
        lib = self.directory / 'lib'; lib.mkdir()
        jar = lib / 'opaque.jar'
        with zipfile.ZipFile(jar, 'w') as archive:
            archive.writestr('example.class', b'fixture')
        item = {'coordinate': 'example:library:jar:classes:1', 'sha256': INVENTORY.digest(jar),
                'authority': 'distribution-pom-resolution-and-byte-match'}
        reviewed = {'lib/opaque.jar': item}
        self.assertEqual({item['coordinate']}, INVENTORY.bootstrap(self.directory, reviewed))
        for change in ('authority', 'bytes', 'missing', 'extra'):
            candidate = copy.deepcopy(reviewed)
            if change == 'authority':
                candidate['lib/opaque.jar']['authority'] = 'filename'
            elif change == 'bytes':
                candidate['lib/opaque.jar']['sha256'] = '0' * 64
            elif change == 'missing':
                candidate['lib/missing.jar'] = item
            else:
                (lib / 'extra.jar').write_bytes(b'extra')
            with self.subTest(change=change), self.assertRaises(ValueError):
                INVENTORY.bootstrap(self.directory, candidate)

    def test_reviewed_distribution_covers_guava_classifier_and_replaced_libraries(self):
        distribution = self.contract['distribution']
        self.assertEqual(51, len(distribution))
        coordinates = {item['coordinate'] for item in distribution.values()}
        self.assertIn('com.google.guava:guava:jar::33.8.0-jre', coordinates)
        self.assertNotIn('com.google.guava:guava:jar::33.7.1-jre', coordinates)
        self.assertIn('com.google.inject:guice:jar:classes:5.1.0', coordinates)
        self.assertIn('jakarta.annotation:jakarta.annotation-api:jar::1.3.5', coordinates)
        self.assertIn('commons-logging:commons-logging:jar::1.4.0', coordinates)
        self.assertEqual(PLEXUS_UTILS + '3.7.0', distribution['lib/plexus-utils-3.7.0.jar']['coordinate'])
        self.assertEqual('89f182529e4919ff6206481b42a6f36984ef8368c2c9fbb2f0b729d72cbe0c2b',
                         distribution['lib/plexus-utils-3.7.0.jar']['sha256'])
        self.assertEqual('org.codehaus.plexus:plexus-classworlds:jar::2.12.2',
                         distribution['boot/plexus-classworlds-2.12.2.jar']['coordinate'])
        self.assertNotIn('org.slf4j:jcl-over-slf4j:jar::2.0.20', coordinates)
        self.assertFalse(any(value.startswith(('org.jline:', 'javax.annotation:'))
                             for value in coordinates))
        self.assertEqual(9, sum(value.startswith('org.apache.maven.resolver:')
                                and value.endswith(':2.0.27') for value in coordinates))

    def test_prepare_rejects_obsolete_and_unreviewed_maven_versions(self):
        for version in ('3.10.1', '3.10.2', '3.10.4'):
            (self.directory / 'maven-version.txt').write_text(
                f'Apache Maven {version} (fixture)\n'
                f'Maven home: {self.directory}\nJava version: 21.0.12.1\n')
            with self.subTest(version=version), patch.object(INVENTORY.subprocess, 'run') as run, \
                    self.assertRaisesRegex(ValueError, 'Unreviewed Maven version'):
                INVENTORY.prepare(self.directory)
            run.assert_not_called()

    def test_missing_dynamic_provider_and_processor_execution_logs_fail(self):
        path = self.directory / 'verify.log'
        path.write_text('[INFO] BUILD SUCCESS\n')
        with self.assertRaisesRegex(ValueError, 'processor path'):
            INVENTORY.execution_paths(path, {}, self.directory)

    def test_failed_recollection_removes_previous_scan_ready_outputs(self):
        previous = self.directory / 'previous.cdx.json'
        previous.write_text('{}')
        (self.directory / 'inventory.json').write_text('{}')
        (self.directory / 'execution-scope.json').write_text('{}')
        with patch('sys.argv', ['inventory', 'collect', '--directory', str(self.directory),
                               '--bom', str(previous)]), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(1, INVENTORY.main())
        self.assertFalse(previous.exists())
        self.assertFalse((self.directory / 'inventory.json').exists())
        self.assertFalse((self.directory / 'execution-scope.json').exists())


if __name__ == '__main__':
    unittest.main()
