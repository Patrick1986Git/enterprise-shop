#!/bin/sh
# ----------------------------------------------------------------------------
# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.
# ----------------------------------------------------------------------------

# ----------------------------------------------------------------------------
# Apache Maven Wrapper startup batch script, version 3.3.4
#
# Repository acquisition policy for the reviewed Maven Central ZIP.
# MAVEN_USER_HOME selects the local wrapper cache.
# MVNW_VERBOSE=true reports cache reuse.
# ----------------------------------------------------------------------------

set -euf

case "$(uname)" in
CYGWIN* | MINGW*)
  [ -z "${JAVA_HOME-}" ] || JAVA_HOME="$(cygpath --unix "$JAVA_HOME")"
  ;;
esac

# hash string like Java String::hashCode
hash_string() {
  str="${1:-}" h=0
  while [ -n "$str" ]; do
    char="${str%"${str#?}"}"
    h=$(((h * 31 + $(LC_CTYPE=C printf %d "'$char")) % 4294967296))
    str="${str#?}"
  done
  printf %x\\n $h
}

verbose() { :; }
[ "${MVNW_VERBOSE-}" != true ] || verbose() { printf %s\\n "${1-}"; }

die() {
  printf %s\\n "$1" >&2
  exit 1
}

trim() {
  # MWRAPPER-139:
  #   Trims trailing and leading whitespace, carriage returns, tabs, and linefeeds.
  #   Needed for removing poorly interpreted newline sequences when running in more
  #   exotic environments such as mingw bash on Windows.
  printf "%s" "${1}" | tr -d '[:space:]'
}

scriptDir="$(dirname "$0")"
scriptName="$(basename "$0")"

# The wrapper properties and scripts/validate-maven-wrapper.py share these pins.
reviewedDistributionUrl='https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.10.3/apache-maven-3.10.3-bin.zip'
reviewedDistributionSha256='2de8fb0ea3128cf57d070602a2aa05821647943e1e09bd36f29eb1f7b2bd935d'
distributionUrl=''
distributionSha256Sum=''
while IFS="=" read -r key value; do
  case "${key-}" in
  distributionUrl) distributionUrl=$(trim "${value-}") ;;
  distributionSha256Sum) distributionSha256Sum=$(trim "${value-}" | tr '[:upper:]' '[:lower:]') ;;
  esac
done <"$scriptDir/.mvn/wrapper/maven-wrapper.properties"
[ "$distributionUrl" = "$reviewedDistributionUrl" ] || die "Maven Wrapper requires the reviewed Maven Central ZIP URL"
[ "$distributionSha256Sum" = "$reviewedDistributionSha256" ] || die "Maven Wrapper requires the reviewed distribution SHA-256 pin"
[ -z "${MVNW_REPOURL:+set}" ] || die "Maven Wrapper forbids MVNW_REPOURL for this distribution"
[ -z "${MVNW_USERNAME:+set}${MVNW_PASSWORD:+set}" ] || die "Maven Wrapper forbids distribution credentials"

distributionUrlName="${distributionUrl##*/}"
distributionUrlNameMain="${distributionUrlName%-bin.zip}"
MVN_CMD="mvn${scriptName#mvnw}"
MAVEN_USER_HOME="${MAVEN_USER_HOME:-${HOME}/.m2}"
MAVEN_HOME="${MAVEN_USER_HOME}/wrapper/dists/$distributionUrlNameMain/$(hash_string "$distributionUrl")"
cache_parent="${MAVEN_HOME%/*}"

exec_maven() {
  unset MVNW_VERBOSE MVNW_USERNAME MVNW_PASSWORD MVNW_REPOURL || :
  exec "$MAVEN_HOME/bin/$MVN_CMD" "$@" || die "cannot exec the installed Maven distribution"
}

cache_ready() {
  [ ! -L "$MAVEN_HOME" ] && [ -f "$MAVEN_HOME/bin/$MVN_CMD" ] && [ -x "$MAVEN_HOME/bin/$MVN_CMD" ] &&
    [ -f "$MAVEN_HOME/mvnw.url" ] &&
    [ "$(cat -- "$MAVEN_HOME/mvnw.url" 2>/dev/null)" = "$distributionUrl" ]
}

if [ -e "$MAVEN_HOME" ] || [ -L "$MAVEN_HOME" ]; then
  cache_ready || die "Maven Wrapper found an unexpected distribution cache entry"
  verbose "Maven Wrapper found the installed distribution for the reviewed URL"
  exec_maven "$@"
fi

for tool in curl unzip; do
  command -v "$tool" >/dev/null || die "Maven Wrapper requires $tool to acquire the reviewed ZIP"
done
if command -v sha256sum >/dev/null; then
  checksum() { sha256sum; }
elif command -v shasum >/dev/null; then
  checksum() { shasum -a 256; }
else
  die "Maven Wrapper requires sha256sum or shasum to verify the reviewed ZIP"
fi

# Stage under the cache parent so installing the complete directory is a rename.
mkdir -p -- "$cache_parent" || die "Maven Wrapper could not create the distribution cache"
TMP_DOWNLOAD_DIR=''
download_pid=''
clean() {
  if [ -n "$download_pid" ]; then
    kill "$download_pid" 2>/dev/null || :
    wait "$download_pid" 2>/dev/null || :
  fi
  if [ -n "$TMP_DOWNLOAD_DIR" ]; then
    rm -rf -- "$TMP_DOWNLOAD_DIR"
  fi
}
trap clean EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
TMP_DOWNLOAD_DIR="$(mktemp -d -- "$cache_parent/.mvnw-download.XXXXXXXX")" ||
  die "Maven Wrapper could not create a private download directory"

archive="$TMP_DOWNLOAD_DIR/$distributionUrlName"
attempt=1
max_attempts=3
while :; do
  rm -f -- "$archive" || die "Maven Wrapper could not discard the partial ZIP"
  # Disable curlrc and internal retries. HTTP/1.1 also avoids HTTP/2 stream replay.
  curl -q --silent --fail --proto '=https' --tlsv1.2 --http1.1 \
    --connect-timeout 5 --max-time 20 --retry 0 \
    --output "$archive" --write-out '%{http_code}\n' --url "$distributionUrl" \
    >"$TMP_DOWNLOAD_DIR/http-status" 2>/dev/null &
  download_pid=$!
  curl_exit=0
  wait "$download_pid" || curl_exit=$?
  download_pid=''
  http_status="$(cat -- "$TMP_DOWNLOAD_DIR/http-status")"
  case "$http_status" in
  [0-9][0-9][0-9]) ;;
  *) http_status=unknown ;;
  esac

  transfer="curl_exit=$curl_exit http_status=$http_status attempt=$attempt/$max_attempts"
  case "$curl_exit:$http_status" in
  0:200)
    printf 'Maven Wrapper transfer received %s\n' "$transfer" >&2
    break
    ;;
  18:200 | 56:200 | 28:000 | 28:200 | 22:408 | 22:502 | 22:503 | 22:504)
    [ "$attempt" -lt "$max_attempts" ] || die "Maven Wrapper transfer exhausted retry budget ($transfer)"
    printf 'Maven Wrapper transfer will retry in %ss (%s)\n' "$attempt" "$transfer" >&2
    sleep "$attempt"
    attempt=$((attempt + 1))
    ;;
  *) die "Maven Wrapper transfer failed ($transfer)" ;;
  esac
done

digest="$(checksum <"$archive")" || die "Maven Wrapper could not compute the distribution SHA-256"
[ "${digest%% *}" = "$distributionSha256Sum" ] || die "Maven Wrapper distribution SHA-256 mismatch"
printf '%s\n' "Maven Wrapper verified the reviewed distribution SHA-256" >&2

unzip -q "$archive" -d "$TMP_DOWNLOAD_DIR" || die "Maven Wrapper could not extract the verified ZIP"
extracted="$TMP_DOWNLOAD_DIR/$distributionUrlNameMain"
[ -f "$extracted/bin/$MVN_CMD" ] && [ -x "$extracted/bin/$MVN_CMD" ] ||
  die "Maven Wrapper found unexpected contents in the verified ZIP"
printf '%s\n' "$distributionUrl" >"$extracted/mvnw.url"

# Naming the destination parent prevents mv from nesting a concurrent install.
staged="$TMP_DOWNLOAD_DIR/${MAVEN_HOME##*/}"
mv -- "$extracted" "$staged" || die "Maven Wrapper could not stage the verified distribution"
if ! mv -- "$staged" "$cache_parent/" 2>/dev/null; then
  cache_ready || die "Maven Wrapper could not install the verified distribution"
fi

clean || die "Maven Wrapper could not clean the download directory"
exec_maven "$@"
