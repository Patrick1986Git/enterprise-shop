#!/usr/bin/env python3
"""Verify same-workflow scanner evidence before loading its immutable local image."""
import argparse
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('trivy_evidence', ROOT / 'scripts/trivy_candidate_evidence.py')
EVIDENCE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EVIDENCE)
require, sha = EVIDENCE.require, EVIDENCE.sha
SLOTS = [f'{index:02d}' for index in range(12)]


def checkout_head():
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()


def transport_manifest(path):
    transport = json.loads(path.read_text(), object_pairs_hook=EVIDENCE.BUILD.RYUK.ADVISORY.unique_object)
    chunks = transport['chunks']
    require(isinstance(chunks, dict) and 1 <= len(chunks) <= len(SLOTS)
            and list(chunks) == SLOTS[:len(chunks)], 'Missing/out-of-order scanner payload chunks')
    return transport


def validate_ids(ids, count):
    require(isinstance(ids, list) and len(ids) == count and 2 <= count <= len(SLOTS) + 1
            and all(isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,15}', value)
                    and int(value) <= 2**53 - 1 for value in ids)
            and len(set(ids)) == count, 'Missing, duplicate or invalid Trivy artifact IDs')


def publish_handoff(chunks, env, head):
    ids = [env.get('TRIVY_COLLECTION_ID', '')]
    ids.extend(env.get('TRIVY_PAYLOAD_' + slot, '') for slot in SLOTS[:chunks])
    require(not any(env.get('TRIVY_PAYLOAD_' + slot) for slot in SLOTS[chunks:]),
            'Unexpected Trivy artifact IDs for unused payload slots')
    validate_ids(ids, chunks + 1)
    return {'repository': env['GITHUB_REPOSITORY'], 'run': env['GITHUB_RUN_ID'],
            'attempt': env['GITHUB_RUN_ATTEMPT'], 'head': head, 'artifact_ids': ids}


def check_handoff(env, head):
    require(env.get('TRIVY_PRODUCER_RESULT') == 'success', 'Trivy evidence requires a successful producer job')
    raw = env.get('TRIVY_PRODUCER_HANDOFF')
    require(raw, 'Missing Trivy producer handoff. Rerun trivy-candidate with its dependents.')
    handoff = json.loads(raw, object_pairs_hook=EVIDENCE.BUILD.RYUK.ADVISORY.unique_object)
    require(isinstance(handoff, dict) and handoff.keys() == {'repository', 'run', 'attempt', 'head', 'artifact_ids'},
            'Malformed Trivy producer handoff')
    require(handoff['repository'] == env['GITHUB_REPOSITORY'] and handoff['run'] == env['GITHUB_RUN_ID']
            and handoff['head'] == head, 'Trivy producer handoff does not match the repository, run or checkout HEAD')
    attempt = handoff['attempt']
    require(isinstance(attempt, str) and re.fullmatch(r'[1-9][0-9]{0,9}', attempt)
            and int(attempt) <= int(env['GITHUB_RUN_ATTEMPT']), 'Invalid Trivy producer attempt')
    ids = handoff['artifact_ids']
    require(isinstance(ids, list), 'Malformed Trivy artifact ID list')
    validate_ids(ids, len(ids))
    return attempt, ids


def artifact_directories(downloads, attempt, count):
    suffix = f'-attempt-{attempt}' if attempt is not None else ''
    core = downloads / ('trivy-candidate-collection' + suffix)
    chunks = {slot: downloads / ('trivy-candidate-payload-' + slot + suffix) for slot in SLOTS[:count]}
    expected = {core, *chunks.values()}
    require(set(downloads.iterdir()) == expected and all(p.is_dir() and not p.is_symlink() for p in expected),
            'Missing or unexpected Trivy artifact directories for the selected producer attempt')
    return core, chunks


def load(downloads, directory, attempt=None, expected_chunks=None):
    require(not directory.is_relative_to(ROOT.resolve()), 'Loaded scanner source must stay outside the checkout')
    require(not directory.exists(), 'Scanner evidence directory already exists')
    if expected_chunks is not None:
        require(attempt is not None and 1 <= expected_chunks <= len(SLOTS), 'Invalid Trivy download selection')
        core, chunk_dirs = artifact_directories(downloads, attempt, expected_chunks)
    else:
        suffix = f'-attempt-{attempt}' if attempt is not None else ''
        core = downloads / ('trivy-candidate-collection' + suffix)
    transport = transport_manifest(core / 'trivy-candidate/transport.json')
    count = len(transport['chunks'])
    if expected_chunks is None:
        core, chunk_dirs = artifact_directories(downloads, attempt, count)
    else:
        require(count == expected_chunks, 'Trivy artifact IDs do not match the transport manifest')
    shutil.copytree(core / 'trivy-candidate', directory)
    payload = directory / 'payload.tar.gz'
    with payload.open('wb') as output:
        for name, digest in transport['chunks'].items():
            chunk = chunk_dirs[name] / name
            require(set(chunk.parent.iterdir()) == {chunk}, 'Unexpected scanner payload chunk contents')
            data = chunk.read_bytes()
            require(sha(data) == digest, 'Scanner transport chunk drift')
            output.write(data)
    require(sha(payload.read_bytes()) == transport['payload_sha256'], 'Scanner transport payload drift')
    expected = {'image.tar', 'trivy.repeat', 'govulncheck', 'upstream.tar.gz', 'sdk.tar.gz'}
    with tarfile.open(payload) as saved:
        require({m.name for m in saved.getmembers()} == expected and len(saved.getmembers()) == len(expected),
                'Unexpected scanner payload members')
        for member in saved:
            require(member.isfile(), 'Scanner payload cannot contain links/devices')
            (directory / member.name).write_bytes(saved.extractfile(member).read())
    payload.unlink()
    with tarfile.open(directory / 'image.tar') as saved:
        manifest = json.load(saved.extractfile('manifest.json'))
        require(len(manifest) == 1 and len(manifest[0]['Layers']) == 1, 'Ambiguous scanner image archive')
        layer = saved.extractfile(manifest[0]['Layers'][0]).read()
        (directory / 'layer.tar').write_bytes(layer)
        with tarfile.open(fileobj=io.BytesIO(layer)) as filesystem:
            (directory / 'trivy.first').write_bytes(filesystem.extractfile('usr/local/bin/trivy').read())
    EVIDENCE.BUILD.prepare((directory / 'upstream.tar.gz').read_bytes(), directory / 'source')
    head = checkout_head()
    candidate = json.loads(EVIDENCE.CONTRACT.read_text())
    EVIDENCE.validate_build(candidate, directory, head)
    upstream = ROOT / '.tmp/container-security/auxiliary/scanner-provenance'
    require(not upstream.exists(), 'Upstream provenance directory already exists')
    shutil.copytree(core / 'container-security/auxiliary/scanner-provenance', upstream)
    EVIDENCE.validate_upstream(upstream)
    try:
        EVIDENCE.validate_compatibility(core / 'trivy-compatibility', candidate, head)
    except EVIDENCE.DatabaseExpired as error:
        producer = f' from producer attempt {attempt}' if attempt is not None else ''
        raise ValueError(f'{error}{producer}. Start a fresh CI run on {head} '
                         'or rerun trivy-candidate with its dependents.') from None
    shutil.copytree(core / 'trivy-compatibility', directory / 'compatibility')
    subprocess.run(['docker', 'load', '-i', str(directory / 'image.tar')], check=True)
    EVIDENCE.BINARY.inspect_configuration(candidate['image_reference'], candidate['image_id'])
    print('Verified current-HEAD upstream source, independent compiler, repeat binaries, advisory analysis, package and behavior evidence.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--publish-handoff', type=Path, metavar='TRANSPORT_MANIFEST')
    mode.add_argument('--check-handoff', action='store_true')
    parser.add_argument('--downloads', type=Path, default=ROOT / '.tmp/trivy-downloads')
    parser.add_argument('--directory', type=Path, default=EVIDENCE.runtime_directory())
    parser.add_argument('--producer-attempt', type=int)
    parser.add_argument('--expected-chunks', type=int)
    args = parser.parse_args()
    try:
        if args.publish_handoff:
            transport = transport_manifest(args.publish_handoff)
            handoff = publish_handoff(len(transport['chunks']), os.environ, checkout_head())
            with Path(os.environ['GITHUB_OUTPUT']).open('a') as output:
                print('handoff=' + json.dumps(handoff, separators=(',', ':')), file=output)
        elif args.check_handoff:
            attempt, ids = check_handoff(os.environ, checkout_head())
            with Path(os.environ['GITHUB_OUTPUT']).open('a') as output:
                print('artifact-ids=' + ','.join(ids), file=output)
                print('attempt=' + attempt, file=output)
                print('chunks=' + str(len(ids) - 1), file=output)
            print(f'Validated Trivy producer attempt {attempt} for this run with {len(ids)} artifacts.')
        else:
            load(args.downloads.resolve(), args.directory.resolve(), args.producer_attempt, args.expected_chunks)
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, subprocess.SubprocessError) as error:
        parser.exit(1, 'Scanner loading rejected: ' + str(error) + '\n')


if __name__ == '__main__':
    main()
