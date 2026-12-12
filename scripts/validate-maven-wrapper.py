#!/usr/bin/env python3
"""Validate the repository-pinned Maven distribution integrity policy."""

import re
import sys
from pathlib import Path
from urllib.parse import urlparse


PROPERTIES = Path(".mvn/wrapper/maven-wrapper.properties")
UNIX_LAUNCHER = Path("mvnw")
DOCKERFILE = Path("Dockerfile")
EXPECTED_ARCHIVE = "apache-maven-3.10.3-bin.zip"
EXPECTED_DISTRIBUTION_URL = (
    "https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.10.3/"
    + EXPECTED_ARCHIVE
)
EXPECTED_SHA256 = "2de8fb0ea3128cf57d070602a2aa05821647943e1e09bd36f29eb1f7b2bd935d"
SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
BUILDER_UNZIP_INSTALL = """RUN apt-get -o APT::Update::Error-Mode=any update \\
    && apt-get install --no-install-recommends --no-remove -y unzip libssl3 libc-bin libc6 locales \\
    && rm -rf /var/lib/apt/lists/*"""


def read_properties(path):
    properties = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            raise ValueError(f"{path}: malformed property line: {line}")
        properties[key.strip()] = value.strip()
    return properties


def validate(path=PROPERTIES):
    try:
        properties = read_properties(path)
    except (OSError, ValueError) as error:
        return [str(error)]

    violations = []
    distribution_url = properties.get("distributionUrl", "")
    checksum = properties.get("distributionSha256Sum", "")

    if urlparse(distribution_url).scheme != "https":
        violations.append("distributionUrl must use HTTPS")
    if distribution_url != EXPECTED_DISTRIBUTION_URL:
        violations.append(
            f"distributionUrl must select the reviewed archive {EXPECTED_ARCHIVE} from Maven Central"
        )
    if not SHA256.fullmatch(checksum):
        violations.append(
            "distributionSha256Sum must contain exactly 64 hexadecimal characters"
        )
    elif checksum.lower() != EXPECTED_SHA256:
        violations.append(
            f"distributionSha256Sum must match the reviewed digest for {EXPECTED_ARCHIVE}"
        )
    return violations


def validate_dockerfile(path=DOCKERFILE):
    try:
        contents = path.read_text(encoding="utf-8")
    except OSError as error:
        return [str(error)]

    first_wrapper_invocation = contents.find("./mvnw")
    unzip_install = contents.find(BUILDER_UNZIP_INSTALL)
    if unzip_install == -1 or not 0 <= unzip_install < first_wrapper_invocation:
        return [
            "Dockerfile builder must install unzip without recommended packages before "
            "its first ./mvnw invocation"
        ]
    return []


def validate_unix_launcher(path=UNIX_LAUNCHER):
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        return [str(error)]

    pins = {
        "reviewedDistributionUrl": EXPECTED_DISTRIBUTION_URL,
        "reviewedDistributionSha256": EXPECTED_SHA256,
    }
    return [
        f"{path} must require the reviewed {name} pin"
        for name, value in pins.items()
        if [line for line in lines if line.startswith(f"{name}=")] != [f"{name}='{value}'"]
    ]


def main():
    violations = validate() + validate_unix_launcher() + validate_dockerfile()
    if violations:
        print("Maven Wrapper integrity policy violations:", file=sys.stderr)
        for violation in violations:
            print(f"- {violation}", file=sys.stderr)
        return 1
    print(f"Maven Wrapper integrity policy is valid for {EXPECTED_ARCHIVE}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
