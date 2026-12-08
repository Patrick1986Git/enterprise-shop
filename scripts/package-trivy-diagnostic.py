#!/usr/bin/env python3
"""Archive measurements from the separate diagnostic workflow after its trust gate."""
import hashlib
import importlib.util
import json
import os
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / '.tmp/trivy-candidate'
PROVENANCE = ROOT / '.tmp/container-security/auxiliary/scanner-provenance'
OUT = ROOT / '.tmp/trivy-diagnostic'
CHUNK_SIZE = 24 * 1024 * 1024

spec = importlib.util.spec_from_file_location('trivy_builder', ROOT / 'scripts/build-trivy-candidate.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)

OUT.mkdir()
head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
if head != os.environ['GITHUB_SHA']:
    raise ValueError('Diagnostic checkout differs from the dispatched commit')

cleanup = {}
for name in ('cache-first', 'cache-repeat', 'cache-analysis'):
    path = BUILD_DIR / name
    if path.exists():
        if path.is_symlink() or not path.is_dir():
            raise ValueError(f'Unexpected disposable cache path {path}')
        builder.remove_cache(path)
    cleanup[name] = not path.exists()
(OUT / 'cache-cleanup.json').write_text(json.dumps(cleanup, indent=2) + '\n')

def selected(path):
    relative = path.relative_to(BUILD_DIR)
    if any(part.startswith('cache-') or part == 'source' for part in relative.parts[:-1]):
        return False
    if relative.parts[0] == 'transport' or relative.name == 'payload.tar.gz':
        return False
    if relative.as_posix() in ('trivy.first', 'layer.tar') and (BUILD_DIR / 'image.tar').is_file():
        return False
    return path.is_file() and not path.is_symlink()

archive_path = OUT / 'diagnostic.tar.gz'
with tarfile.open(archive_path, 'w:gz', compresslevel=5) as archive:
    for path in sorted(BUILD_DIR.rglob('*')):
        if selected(path):
            archive.add(path, arcname='candidate/' + path.relative_to(BUILD_DIR).as_posix(), recursive=False)
    for name in ('attestation.json', 'upstream.json', 'result.json'):
        path = PROVENANCE / name
        if path.is_file() and not path.is_symlink():
            archive.add(path, arcname='upstream/' + name, recursive=False)
    archive.add(OUT / 'cache-cleanup.json', arcname='cache-cleanup.json', recursive=False)

index = {
    'authority': 'diagnostic-only',
    'repository_head': head,
    'run_id': os.environ['GITHUB_RUN_ID'],
    'run_attempt': os.environ['GITHUB_RUN_ATTEMPT'],
    'restore_first_binary_and_layer_from_image_tar': (BUILD_DIR / 'image.tar').is_file(),
    'chunks': [],
}
bundle_hash = hashlib.sha256()
with archive_path.open('rb') as stream:
    while part := stream.read(CHUNK_SIZE):
        chunk = f'{len(index["chunks"]):02d}'
        if len(index['chunks']) >= 16:
            raise ValueError('Diagnostic archive exceeds the bounded transport capacity')
        bundle_hash.update(part)
        (OUT / chunk).write_bytes(part)
        index['chunks'].append({'file': chunk, 'size': len(part), 'sha256': hashlib.sha256(part).hexdigest()})
index['archive_sha256'] = bundle_hash.hexdigest()
archive_path.unlink()
(OUT / 'index.json').write_text(json.dumps(index, indent=2) + '\n')
print(json.dumps(index, indent=2))
