#!/usr/bin/env bash
set -euo pipefail
builder_evidence="${PWD}/.tmp/container-security/builder"
mkdir -p "${builder_evidence}"
git rev-parse HEAD > "${builder_evidence}/source-sha.txt"
test "$(cat "${builder_evidence}/source-sha.txt")" = "${EXPECTED_SOURCE_SHA}"
for stage in builder app; do
  image="enterprise-shop/${stage}:ci"
  docker image inspect "${image}" > "${builder_evidence}/${stage}-image.json"
  test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "${image}")" = linux/amd64
  python3 - "$image" "${builder_evidence}/${stage}-identity.tar" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, 'scripts')
import auxiliary_binary_evidence as identity
identity.inspect_configuration(sys.argv[1], proof=Path(sys.argv[2]))
PY
  docker run --rm --platform linux/amd64 --entrypoint java "${image}" \
    -XshowSettings:properties -version > "${builder_evidence}/${stage}-java.txt" 2>&1
  grep -E '^[[:space:]]*java.specification.version = 21$' "${builder_evidence}/${stage}-java.txt"
  docker run --rm --platform linux/amd64 --entrypoint cat "${image}" /opt/java/openjdk/release > "${builder_evidence}/${stage}-jdk-release.txt"
  docker run --rm --platform linux/amd64 --entrypoint cat "${image}" /etc/os-release > "${builder_evidence}/${stage}-os-release.txt"
  docker run --rm --platform linux/amd64 --entrypoint dpkg-query "${image}" \
    -W '-f=${Package}\t${Version}\t${Architecture}\t${db:Status-Status}\t${source:Package}\n' > "${builder_evidence}/${stage}-dpkg.tsv"
  docker run --rm --platform linux/amd64 --entrypoint sh "${image}" \
    -c 'find /opt/java/openjdk/bin /opt/java/openjdk/lib /opt/java/openjdk/jmods -type f 2>/dev/null || test ! -d /opt/java/openjdk/jmods' \
    > "${builder_evidence}/${stage}-jdk-files.txt"
done
docker run --rm --platform linux/amd64 --entrypoint javac enterprise-shop/builder:ci -version > "${builder_evidence}/builder-javac.txt" 2>&1
grep -E '^javac 21\.' "${builder_evidence}/builder-javac.txt"
