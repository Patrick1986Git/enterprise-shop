#!/usr/bin/env python3
"""Fail closed on unreviewed root Dockerfile security boundaries."""

import argparse
import hashlib
import http.client
import importlib.util
import json
import math
import os
import re
import ssl
import subprocess
import sys
from itertools import zip_longest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('image_identity', ROOT / 'scripts/auxiliary_binary_evidence.py')
IDENTITY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(IDENTITY)
REVIEWED_STAGES = [
    ('eclipse-temurin:21-jdk-jammy', 'builder'),
    ('eclipse-temurin:21-jre-jammy', 'runtime'),
]
GLIBC_FIXED_VERSION = '2.35-0ubuntu3.19'
GLIBC_PACKAGES = ('libc-bin', 'libc6', 'locales')


def validate_stages(contents):
    stages = []
    for line in contents.splitlines():
        if re.match(r'^\s*FROM\b', line, re.IGNORECASE):
            match = re.fullmatch(r'\s*FROM\s+(\S+)\s+AS\s+(\S+)\s*', line, re.IGNORECASE)
            if not match:
                raise ValueError('Unreviewed Dockerfile FROM instruction')
            stages.append((match[1], match[2]))
    if stages != REVIEWED_STAGES:
        raise ValueError('Root Dockerfile stages require an explicit builder security policy review')

    builder, runtime = re.split(r'(?im)^[ \t]*FROM\b', contents)[1:]
    group_setup = (
        ' && groupadd --system --gid 10001 app'
        ' && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app'
    )
    for stage, body, packages, suffix in (
        ('builder', builder, 'unzip libssl3', ''),
        ('runtime', runtime, 'curl libssl3 openssl', group_setup),
    ):
        commands = (
            'RUN apt-get -o APT::Update::Error-Mode=any update'
            f' && apt-get install --no-install-recommends --no-remove -y {packages} {" ".join(GLIBC_PACKAGES)}'
            ' && rm -rf /var/lib/apt/lists/*' + suffix
        )
        instructions = re.sub(r'[ \t]*\\\n[ \t]*', ' ', body).splitlines()
        require(instructions.count(commands) == 1 and len(re.findall(r'\bapt-get\b', body)) == 2,
                f'Unreviewed {stage} APT package installation')


DIRECTORY = ROOT / '.tmp/container-security/builder'
VDR_REPOSITORY = 'adoptium/temurin-vdr-generator'
VDR_RELEASE_URL = f'https://api.github.com/repos/{VDR_REPOSITORY}/releases/latest'
VDR_USER_AGENT = 'enterprise-shop-builder-security'
VDR_FILES = ('temurin-vdr.json', 'temurin-vdr.sha256', 'jdk-advisory-provenance.json')
BLOCKING = {'HIGH', 'CRITICAL'}
MAX_VERSION_LENGTH = 256
MAX_VERSION_COMPONENTS = 32
MAX_VERSION_COMPONENT_DIGITS = 9
MAX_AFFECTED_RANGE_LENGTH = 4096
MAX_AFFECTED_BOUNDS = 32


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'Duplicate JSON key')
            result[key] = value
        return result
    return json.loads(Path(path).read_text(), object_pairs_hook=unique)


class TemurinAssetRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        source, target = urlsplit(req.full_url), urlsplit(newurl)
        if (source.scheme != 'https' or source.netloc != 'github.com'
                or target.scheme != 'https' or target.netloc != 'release-assets.githubusercontent.com'
                or target.fragment):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_asset(url):
    opener = build_opener(TemurinAssetRedirect())
    request = Request(url, headers={'User-Agent': VDR_USER_AGENT})
    try:
        with opener.open(request, timeout=60) as response:
            require(response.status == 200, 'Incomplete Temurin VDR asset response')
            return response.read()
    except HTTPError as error:
        with error:
            reason = 'redirect rejected' if 300 <= error.code < 400 else f'HTTP {error.code}'
        raise ValueError(f'Temurin VDR asset transfer failed ({reason})') from None
    except (OSError, http.client.HTTPException) as error:
        cause = error.reason if isinstance(error, URLError) else error
        if isinstance(cause, ssl.SSLCertVerificationError):
            reason = 'TLS certificate verification failed'
        elif isinstance(cause, TimeoutError):
            reason = 'timeout'
        else:
            reason = 'connection or incomplete transfer'
        raise ValueError(f'Temurin VDR asset transfer failed ({reason})') from None
    except ValueError:
        raise ValueError('Invalid Temurin VDR asset response or redirect') from None


def fetch_jdk(directory):
    from github_api import GitHubAPIError, fetch_json

    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'policy-result.json').unlink(missing_ok=True)
    for filename in reversed(VDR_FILES):
        (directory / filename).unlink(missing_ok=True)
    try:
        release = fetch_json(VDR_RELEASE_URL, user_agent=VDR_USER_AGENT,
                             token=os.environ.get('TEMURIN_VDR_GITHUB_TOKEN'))
    except GitHubAPIError as error:
        raise ValueError(f'Temurin VDR release metadata {error}') from None
    tag = release['tag_name']
    require(re.fullmatch(r'temurin-vdr-[0-9]{2}-[0-9]{2}-[0-9]{4}-[0-9]+', tag), 'Unexpected Temurin VDR release')
    require(release['draft'] is False and release['prerelease'] is False, 'Unpublished Temurin VDR')
    name = tag + '.json'
    checksum_name = tag + '.sha256'
    selected = [asset for asset in release['assets'] if asset['name'] in {name, checksum_name}]
    assets = {asset['name']: asset for asset in selected}
    require(len(selected) == len(assets) == 2, 'Missing or duplicate Temurin VDR assets')
    prefix = f'https://github.com/{VDR_REPOSITORY}/releases/download/{tag}/'
    require(assets[name]['browser_download_url'] == prefix + name
            and assets[checksum_name]['browser_download_url'] == prefix + checksum_name,
            'Unexpected Temurin VDR asset authority')
    provenance = {'repository': VDR_REPOSITORY, 'tag': tag, 'release_id': release['id'],
                  'asset_id': assets[name]['id'], 'url': prefix + name,
                  'published_at': release['published_at'], 'upstream_immutable': release.get('immutable', False)}
    require(all(type(provenance[key]) is int and provenance[key] > 0 for key in ('release_id', 'asset_id'))
            and isinstance(provenance['published_at'], str) and provenance['published_at']
            and type(provenance['upstream_immutable']) is bool, 'Invalid Temurin VDR release metadata')
    payload = download_asset(prefix + name)
    checksum = download_asset(prefix + checksum_name)
    expected = checksum.decode().strip().split()
    require(len(expected) == 2 and expected[1].lstrip('*') == name
            and re.fullmatch(r'[0-9a-f]{64}', expected[0]), 'Malformed vendor checksum manifest')
    digest = hashlib.sha256(payload).hexdigest()
    require(digest == expected[0], 'Temurin VDR checksum mismatch')
    for filename, actual in ((name, digest), (checksum_name, hashlib.sha256(checksum).hexdigest())):
        asset_digest = assets[filename].get('digest')
        require(asset_digest is None or asset_digest == 'sha256:' + actual, 'GitHub asset digest mismatch')
    provenance['sha256'] = digest
    contents = (payload, checksum, (json.dumps(provenance, indent=2) + '\n').encode())
    with TemporaryDirectory(dir=directory, prefix='.temurin-vdr-') as staged:
        stage = Path(staged)
        for filename, data in zip(VDR_FILES, contents):
            (stage / filename).write_bytes(data)
        # Consumers require provenance, so publish it only after both verified assets.
        try:
            for filename in VDR_FILES:
                (stage / filename).replace(directory / filename)
        except (OSError, KeyboardInterrupt):
            for filename in reversed(VDR_FILES):
                (directory / filename).unlink(missing_ok=True)
            raise
    print(json.dumps(provenance))


def java_version(release):
    fields = dict(re.findall(r'^([A-Z_]+)="([^"]*)"$', release, re.MULTILINE))
    require(fields.get('IMPLEMENTOR') == 'Eclipse Adoptium', 'Unreviewed JDK vendor')
    version = fields.get('JAVA_VERSION', '')
    components = numeric_version(version)
    require(components[0] == 21 and len(components) > 1, 'Malformed/non-Java-21 Temurin version')
    return version


def numeric_version(value):
    # JEP 322 reserves fifth and later components for downstream consumers.
    # Build/pre-release identifiers are separate and are not numeric VDR bounds.
    require(isinstance(value, str) and 0 < len(value) <= MAX_VERSION_LENGTH,
            'Unsupported OpenJDK affected version')
    components = value.split('.')
    require(len(components) <= MAX_VERSION_COMPONENTS
            and all(0 < len(x) <= MAX_VERSION_COMPONENT_DIGITS
                    and re.fullmatch(r'0|[1-9][0-9]*', x) for x in components)
            and components[0] != '0' and components[-1] != '0',
            'Unsupported OpenJDK affected version')
    return tuple(int(x) for x in components)


def version_at_most(current, maximum):
    for left, right in zip_longest(current, maximum, fillvalue=0):
        if left != right:
            return left < right
    return True


def jdk_findings(vdr, version):
    require(vdr.get('bomFormat') == 'CycloneDX' and vdr.get('specVersion') == '1.4'
            and vdr['metadata']['component']['name'] == 'Eclipse Temurin', 'Malformed vendor VDR')
    vulnerabilities = vdr.get('vulnerabilities')
    require(isinstance(vulnerabilities, list) and vulnerabilities, 'Missing vendor JDK advisories')
    current = numeric_version(version)
    grouped = {}
    for vulnerability in vulnerabilities:
        identity = vulnerability['id']
        require(re.fullmatch(r'CVE-\d{4}-\d+', identity), 'Malformed JDK advisory identity')
        grouped.setdefault(identity, []).append(vulnerability)
    findings = []
    for identity, records in grouped.items():
        # Vendor reports repeat advisories across CPU dates. Combine every available
        # bound and rating; an incomplete duplicate cannot erase a complete record.
        complete = [x for x in records if all(a.get('versions') for a in x['affects'])]
        require(complete, f'Missing affected versions: {identity}')
        for record in records:
            require(record['affects'] and all(a['ref'] == 'pkg:github/openjdk/jdk' for a in record['affects']),
                    'Unreviewed JDK advisory target')
            if record not in complete:
                require(record.get('description') and any(record['description'] == x.get('description')
                                                         for x in complete), 'Conflicting incomplete JDK advisory')
        affects = [a for x in complete for a in x['affects']]
        require(isinstance(affects, list) and affects, 'Missing JDK applicability evidence')
        applicable = False
        for affected in affects:
            require(affected['ref'] == 'pkg:github/openjdk/jdk', 'Unreviewed JDK advisory target')
            ranges = affected.get('versions')
            require(isinstance(ranges, list) and ranges, f'Missing affected versions: {identity}')
            for item in ranges:
                # Adoptium's generator encodes OJVG's "affected versions ... and earlier"
                # as generic upper bounds, partitioned by feature version, not exact-only matches.
                require(isinstance(item, dict) and item.get('status', 'affected') == 'affected'
                        and isinstance(item.get('range'), str)
                        and len(item['range']) <= MAX_AFFECTED_RANGE_LENGTH
                        and item['range'].startswith('vers:generic/'), 'Unsupported vendor version semantics')
                bounds = item['range'].removeprefix('vers:generic/').split('|')
                require(len(bounds) <= MAX_AFFECTED_BOUNDS, 'Too many OpenJDK affected bounds')
                for bound in bounds:
                    require(0 < len(bound) <= MAX_VERSION_LENGTH, 'Unsupported OpenJDK affected version')
                    if re.fullmatch(r'[78]u[0-9]{1,9}', bound):
                        continue
                    maximum = numeric_version(bound)
                    if maximum[0] == current[0] and version_at_most(current, maximum):
                        applicable = True
        ratings = [rating for x in records for rating in x['ratings']]
        require(isinstance(ratings, list) and ratings, 'Missing JDK advisory severity')
        scores = [x['score'] for x in ratings if x.get('method') in ('CVSSv3', 'CVSSv31', 'CVSSv4')]
        require(scores and all(type(x) in (int, float) and math.isfinite(x) and 0 <= x <= 10
                               for x in scores), 'Malformed JDK advisory score')
        severity = 'CRITICAL' if max(scores) >= 9 else 'HIGH' if max(scores) >= 7 else 'NON_BLOCKING'
        if applicable and severity in BLOCKING:
            findings.append({'authority': 'Temurin VDR', 'id': identity,
                             'package': 'Eclipse Temurin JDK', 'version': version, 'severity': severity})
    return findings


def dpkg_inventory(text, stage):
    packages = {}
    glibc = {}
    for line in text.splitlines():
        name, version, architecture, status, source = line.split('\t')
        if status != 'installed':
            continue
        require(name and version and source and architecture in ('amd64', 'all') and name not in packages,
                f'Malformed/duplicate {stage} dpkg identity')
        packages[name] = version
        if source == 'glibc':
            glibc[name] = version
    if stage == 'builder':
        require('unzip' in packages, 'Installed builder unzip evidence is missing')
    return packages, glibc


def validate_glibc_inventory(packages, stage):
    missing = sorted(set(GLIBC_PACKAGES) - packages.keys())
    require(not missing, f'{stage} is missing installed glibc packages: {", ".join(missing)}')
    for name, version in packages.items():
        comparison = subprocess.run(
            ['dpkg', '--compare-versions', version, 'ge', GLIBC_FIXED_VERSION],
            capture_output=True, check=False,
        )
        require(comparison.returncode == 0 and not comparison.stderr,
                f'{stage} {name} has revision {version}. Required Jammy revision is {GLIBC_FIXED_VERSION} or newer')


def package_version(package):
    version = package['Version']
    if package.get('Release'):
        version += '-' + package['Release']
    if package.get('Epoch'):
        version = str(package['Epoch']) + ':' + version
    return version


def validate_image(report, bom, packages, image_id, scanner_status, sbom_status, database_status):
    require(type(scanner_status) is int and scanner_status == 0
            and type(sbom_status) is int and sbom_status == 0
            and type(database_status) is int and database_status == 0,
            'Scanner/SBOM/database failure cannot be a clean result')
    require(report['SchemaVersion'] == 2 and report['ArtifactType'] == 'container_image'
            and report['ArtifactName'] == 'enterprise-shop/builder:ci'
            and report['Trivy']['Version'] == '0.75.0', 'Unexpected Trivy image provenance')
    metadata = report['Metadata']
    require(metadata['ImageID'] == image_id and metadata['OS']['Family'] == 'ubuntu'
            and metadata['OS']['Name'] == '22.04', 'Wrong builder image/OS identity')
    results = report['Results']
    require(isinstance(results, list) and results, 'Missing builder raw results')
    os_results = [x for x in results if x['Class'] == 'os-pkgs' and x['Type'] == 'ubuntu']
    require(len(os_results) == 1, 'Missing/ambiguous builder OS inventory')
    observed = {x['Name']: package_version(x) for x in os_results[0]['Packages']}
    require(observed == packages, 'Trivy OS inventory differs from installed builder dpkg packages')
    require(bom['bomFormat'] == 'CycloneDX' and bom['specVersion'] == '1.7'
            and bom['metadata']['component']['name'] == 'enterprise-shop/builder:ci',
            'Malformed/wrong builder CycloneDX identity')
    image_properties = [x['value'] for x in bom['metadata']['component'].get('properties', [])
                        if x.get('name') == 'aquasecurity:trivy:ImageID']
    require(image_properties == [image_id], 'Builder CycloneDX belongs to a different image')
    components = bom['components']
    require(isinstance(components, list) and components, 'Missing builder SBOM components')
    os_components = {x['name']: x['version'] for x in components
                     if x.get('purl', '').startswith('pkg:deb/ubuntu/')}
    require(os_components == packages, 'Builder CycloneDX omits/changes installed OS packages, including unzip')
    blocked = []
    component_count = 0
    for result in results:
        contents = result.get('Packages', [])
        require(isinstance(contents, list), 'Malformed raw package evidence')
        component_count += len(contents)
        identities = {(x['Name'], package_version(x)) for x in contents}
        vulnerabilities = result.get('Vulnerabilities')
        if vulnerabilities is None:
            vulnerabilities = []
        require(isinstance(vulnerabilities, list), 'Malformed raw vulnerability evidence')
        for vulnerability in vulnerabilities:
            severity = vulnerability['Severity']
            require(severity in {'UNKNOWN', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL'}
                    and vulnerability['VulnerabilityID']
                    and (vulnerability['PkgName'], vulnerability['InstalledVersion']) in identities,
                    'Malformed/uninventoried vulnerability')
            if severity in BLOCKING:
                blocked.append({'authority': 'Trivy', 'target': result['Target'],
                                'id': vulnerability['VulnerabilityID'], 'package': vulnerability['PkgName'],
                                'version': vulnerability['InstalledVersion'], 'severity': severity})
    return {'raw_package_count': component_count, 'dpkg_package_count': len(packages),
            'sbom_component_count': len(components), 'unzip': packages['unzip'], 'blocked': blocked}


def build_provenance(document, image_id, builder_target, *, proof=None, docker_id=None):
    descriptor_present = 'containerimage.descriptor' in document
    if descriptor_present:
        require(isinstance(document['containerimage.descriptor'], dict), 'Malformed publisher descriptor')
    if proof is not None:
        require(IDENTITY.configuration_evidence(proof, docker_id,
                    document['containerimage.descriptor'] if descriptor_present else None) == image_id,
                'Publisher metadata belongs to a different original configuration')
    else:
        require(not descriptor_present and 'containerimage.digest' not in document,
                'Publisher descriptor requires original image evidence')
    require('containerimage.config.digest' in document or (proof is not None and descriptor_present),
            'Missing publisher configuration/descriptor authority')
    if 'containerimage.config.digest' in document:
        require(document['containerimage.config.digest'] == image_id, 'Build metadata belongs to a different image')
    if 'containerimage.digest' in document:
        require(document['containerimage.digest'] == docker_id, 'Conflicting publisher image digest')
    provenance = document['buildx.build.provenance']
    require(provenance['buildType'] == 'https://mobyproject.org/buildkit@v1', 'Unreviewed build provenance')
    invocation = provenance['invocation']
    require(invocation['environment']['platform'] == 'linux/amd64'
            and invocation['configSource']['entryPoint'] == 'Dockerfile', 'Wrong build platform/Dockerfile')
    target = invocation['parameters']['args'].get('target')
    require(target == 'builder' if builder_target else target in (None, 'runtime'), 'Wrong image build target')
    bases = {}
    for material in provenance['materials']:
        for base in ('21-jdk-jammy', '21-jre-jammy'):
            if material['uri'] == f'pkg:docker/eclipse-temurin@{base}?platform=linux%2Famd64':
                digest = material['digest']['sha256']
                require(re.fullmatch(r'[0-9a-f]{64}', digest) and base not in bases, 'Invalid/duplicate base identity')
                bases[base] = 'sha256:' + digest
    expected = {'21-jdk-jammy'} if builder_target else {'21-jdk-jammy', '21-jre-jammy'}
    require(bases.keys() == expected, 'Missing builder/runtime base materials')
    for base, digest in bases.items():
        identifier = f'docker-image://docker.io/library/eclipse-temurin:{base}@{digest}'
        sources = [x['op']['Op']['source'] for x in provenance['buildConfig']['llbDefinition']
                   if x.get('op', {}).get('Op', {}).get('source', {}).get('identifier') == identifier]
        require(sources and all(x['attrs']['image.resolvemode'] == 'pull' for x in sources),
                'Build provenance does not prove a freshly resolved base')
    return bases


def image_provenance(document, observed, proof, builder_target):
    require(observed['Os'] == 'linux' and observed['Architecture'] == 'amd64', 'Wrong Docker image platform')
    config_id = IDENTITY.configuration_evidence(proof, observed['Id'])
    return config_id, build_provenance(document, config_id, builder_target, proof=proof, docker_id=observed['Id'])


def evaluate(directory):
    output = directory / 'policy-result.json'
    output.unlink(missing_ok=True)
    validate_stages((ROOT / 'Dockerfile').read_text())
    report = read_json(directory / 'trivy-raw.json')
    bom = read_json(directory / 'builder.cdx.json')
    builder = read_json(directory / 'builder-image.json')[0]
    require(builder['Os'] == 'linux' and builder['Architecture'] == 'amd64', 'Wrong builder platform')
    builder_config, bases = image_provenance(read_json(directory / 'builder-build.json'), builder,
                                             directory / 'builder-identity.tar', True)
    runtime = read_json(directory / 'app-image.json')[0]
    _, runtime_bases = image_provenance(read_json(directory / 'app-build.json'), runtime,
                                      directory / 'app-identity.tar', False)
    require(bases['21-jdk-jammy'] == runtime_bases['21-jdk-jammy'], 'Builder base changed between target exports')
    source = (directory / 'source-sha.txt').read_text().strip()
    require(re.fullmatch(r'[0-9a-f]{40}', source) and source ==
            subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
            'Missing/stale exact source identity')
    packages, builder_glibc = dpkg_inventory((directory / 'builder-dpkg.tsv').read_text(), 'builder')
    result = validate_image(report, bom, packages, builder['Id'],
                            int((directory / 'scanner-exit-status.txt').read_text()),
                            int((directory / 'sbom-exit-status.txt').read_text()),
                            int((directory / 'database-exit-status.txt').read_text()))
    version = java_version((directory / 'builder-jdk-release.txt').read_text())
    require((directory / 'builder-javac.txt').read_text().strip() == 'javac ' + version,
            'Builder javac differs from JDK release')
    vdr = read_json(directory / 'temurin-vdr.json')
    provenance = read_json(directory / 'jdk-advisory-provenance.json')
    require(provenance['repository'] == VDR_REPOSITORY and provenance['sha256'] ==
            hashlib.sha256((directory / 'temurin-vdr.json').read_bytes()).hexdigest(), 'Stale/tampered JDK evidence')
    result['blocked'] += jdk_findings(vdr, version)
    result.update({'source_sha': source, 'builder_image_id': builder_config,
                   'builder_docker_image_id': builder['Id'], 'jdk_version': version,
                   'base_identities': runtime_bases,
                   'runtime_java_version': java_version((directory / 'app-jdk-release.txt').read_text()),
                   'jdk_advisory_provenance': provenance, 'threshold': sorted(BLOCKING),
                   'exceptions': []})
    runtime_packages, runtime_glibc = dpkg_inventory((directory / 'app-dpkg.tsv').read_text(), 'runtime')
    validate_glibc_inventory(builder_glibc, 'builder')
    validate_glibc_inventory(runtime_glibc, 'runtime')
    result['glibc_packages'] = {'builder': builder_glibc, 'runtime': runtime_glibc}
    result['builder_only_os_packages'] = sorted(packages.keys() - runtime_packages)
    builder_files = set((directory / 'builder-jdk-files.txt').read_text().splitlines())
    runtime_files = set((directory / 'app-jdk-files.txt').read_text().splitlines())
    result['builder_only_jdk_files'] = sorted(builder_files - runtime_files)
    output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    return 1 if result['blocked'] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('stages', 'fetch-jdk', 'evidence'))
    parser.add_argument('--directory', type=Path, default=DIRECTORY)
    args = parser.parse_args()
    try:
        if args.command == 'stages':
            validate_stages((ROOT / 'Dockerfile').read_text())
        elif args.command == 'fetch-jdk':
            fetch_jdk(args.directory)
        else:
            return evaluate(args.directory)
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        print(f'Invalid builder security evidence: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
