#!/usr/bin/env python3
"""Check tracked Markdown and the source-derived stack table, offline by default."""

import argparse
import html
import json
import os
import posixpath
import re
import string
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from functools import cache
from pathlib import Path, PurePosixPath
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]
INDEX = PurePosixPath("docs/README.md")
OVERVIEW = PurePosixPath("docs/architecture/overview.md")
BEGIN = "<!-- BEGIN MANAGED TECHNOLOGY PINS -->"
END = "<!-- END MANAGED TECHNOLOGY PINS -->"

POM = PurePosixPath("pom.xml")
WRAPPER = PurePosixPath(".mvn/wrapper/maven-wrapper.properties")
POSTGRES = PurePosixPath("docker/postgres/Dockerfile")
RYUK = PurePosixPath(".github/security/ryuk/candidate.json")
GOSU = PurePosixPath(".github/security/gosu/candidate.json")
MAVEN_NAMESPACE = {"": "http://maven.apache.org/POM/4.0.0"}
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*)$")
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
ESCAPE = rf"\\([{re.escape(string.punctuation)}])"
INLINE_CODE = re.compile(rf"{ESCAPE}|(?<!`)(?P<ticks>`+)(?!`)(?P<code>.*?)(?<!`)(?P=ticks)(?!`)")
INLINE_LINK = re.compile(
    rf"{ESCAPE}|(?P<image>!)?\[(?:{ESCAPE}|[^\[\]\\])*\]\([ \t]*"
    rf"(?:<(?P<angle>(?:{ESCAPE}|[^<>\\])*)>|"
    rf"(?P<bare>(?:{ESCAPE}|[^()\\\s]|\([^()\\\s]*\))*))"
    r"""(?:[ \t]+(?:"[^"]*"|'[^']*'))?[ \t]*\)"""
)
EXTERNAL = re.compile(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|//)")


def tracked_paths(root):
    result = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE)
    return {PurePosixPath(os.fsdecode(path)) for path in result.stdout.split(b"\0") if path}


def read_tracked(root, files, path):
    if path not in files:
        raise ValueError(f"{path}: expected a tracked file present in the worktree")
    try:
        return (root / path).read_bytes().decode("utf-8")
    except UnicodeError as error:
        raise ValueError(f"{path}: expected UTF-8 text") from error


def prose_lines(contents):
    fence = ""
    for line in contents.splitlines():
        match = FENCE.match(line)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = ""
            yield ""
        elif match and (match[1].startswith("~") or "`" not in match[2]):
            fence = match[1]
            yield ""
        elif line.startswith(("    ", "\t")):
            yield ""
        else:
            yield line


def markdown(contents):
    anchors = set()
    links = []
    prose = COMMENT.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), "\n".join(prose_lines(contents)))
    for number, line in enumerate(prose.split("\n"), 1):
        heading = HEADING.match(line)
        if heading:
            title = re.sub(r"[ \t]+#+[ \t]*$", "", heading[1]).strip()
            title = INLINE_CODE.sub(lambda match: match["code"] if match["code"] is not None else match[0], title)
            slug = re.sub(r"[^\w -]", "", html.unescape(title).lower()).replace(" ", "-")
            anchor = slug
            suffix = 1
            while anchor in anchors:
                anchor = f"{slug}-{suffix}"
                suffix += 1
            anchors.add(anchor)
        visible = INLINE_CODE.sub(lambda match: " " * len(match[0]) if match["code"] is not None else match[0], line)
        for link in INLINE_LINK.finditer(visible):
            destination = link["angle"] if link["angle"] is not None else link["bare"]
            if destination is not None:
                links.append((number, html.unescape(re.sub(ESCAPE, r"\1", destination)), bool(link["image"])))
    return anchors, links


def navigation_errors(root, tracked, files, documents):
    errors = []
    indexed = set()
    directories = {parent for path in files for parent in path.parents}

    @cache
    def references(path):
        return markdown(read_tracked(root, files, path))

    for document in sorted(documents):
        if document not in files:
            errors.append(f"{document}: tracked document is missing from the worktree")
            continue
        for number, destination, image in references(document)[1]:
            if not destination or EXTERNAL.match(destination):
                continue
            location = f"{document}:{number}"
            url, _, fragment = destination.partition("#")
            try:
                path = unquote(url.partition("?")[0], errors="strict")
                fragment = unquote(fragment, errors="strict")
            except UnicodeError:
                errors.append(f"{location}: invalid UTF-8 escape in {destination!r}")
                continue
            if path.startswith("/"):
                target = PurePosixPath(posixpath.normpath(path.lstrip("/")))
            elif path:
                target = PurePosixPath(posixpath.normpath(str(document.parent / path)))
            else:
                target = document
            if target not in directories and (target not in files or path.endswith("/")):
                errors.append(f"{location}: {destination!r} does not name a tracked file or directory")
                continue
            if fragment and target in files and target.suffix == ".md" and fragment not in references(target)[0]:
                errors.append(f"{location}: {target} has no heading anchor #{fragment}")
                continue
            if document == INDEX and not image:
                indexed.add(target)

    if INDEX not in tracked:
        errors.append(f"{INDEX}: expected a tracked documentation index")
    for path in sorted(documents - indexed - {INDEX}):
        if path.is_relative_to("docs"):
            errors.append(f"{INDEX}: add a direct link to {path}")
    return errors


def exactly_one(values, source, field):
    if len(values) != 1:
        raise ValueError(f"{source}: expected exactly one {field}, found {len(values)}")
    return values[0]


def literal(value, pattern, source, field):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"{source}: {field} must be a supported literal value")
    return value


def pom_versions(contents):
    def field(element, name):
        item = exactly_one(element.findall(name, MAVEN_NAMESPACE), POM, name)
        return (item.text or "").strip() if not len(item) else ""

    try:
        project = ET.fromstring(contents)
    except ET.ParseError as error:
        raise ValueError(f"{POM}: malformed XML ({error})") from error
    parent = exactly_one(project.findall("parent", MAVEN_NAMESPACE), POM, "parent")
    if (field(parent, "groupId"), field(parent, "artifactId")) != (
        "org.springframework.boot", "spring-boot-starter-parent"
    ):
        raise ValueError(f"{POM}: expected the declared Spring Boot starter parent")
    spring = literal(field(parent, "version"), VERSION + r"(?:[-.][A-Za-z0-9]+)*", POM, "parent version")
    java = literal(field(project, "properties/java.version"), r"[1-9][0-9]*", POM, "java.version")
    return spring, java


def maven_version(contents):
    urls = re.findall(r"^[ \t]*distributionUrl[ \t]*=([^\r\n]*)", contents, re.MULTILINE)
    url = exactly_one(urls, WRAPPER, "distributionUrl").strip()
    archive = re.fullmatch(rf"https://[^\s?#]+/apache-maven/(?P<version>{VERSION})/"
                           r"apache-maven-(?P=version)-bin\.zip", url)
    if not archive:
        raise ValueError(f"{WRAPPER}: distributionUrl must name a Maven distribution ZIP with matching versions")
    return archive["version"]


def postgres_base(contents):
    stages = re.findall(r"^[ \t]*FROM(?=[ \t\r\n]|$)([^\r\n]*)", contents, re.MULTILINE | re.IGNORECASE)
    if not stages:
        raise ValueError(f"{POSTGRES}: missing the final FROM instruction")
    final = re.fullmatch(r"(\S+)(?:[ \t]+AS[ \t]+[A-Za-z0-9_.-]+)?", stages[-1].strip(), re.IGNORECASE)
    image = final[1] if final else ""
    return literal(image, r"(?:docker\.io/library/)?postgres:[1-9][0-9]*(?:[.-][a-zA-Z0-9_.-]+)?"
                   r"(?:@sha256:[0-9a-f]{64})?", POSTGRES, "final FROM PostgreSQL image")


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def compiler_version(contents, source, fields, prefix):
    try:
        value = json.loads(contents, object_pairs_hook=unique_fields)
        for field in fields:
            value = value[field]
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(f"{source}: cannot read {'.'.join(fields)} ({error})") from error
    return literal(value, prefix + VERSION, source, ".".join(fields)).removeprefix(prefix)


def stack_table(root, files):
    spring, java = pom_versions(read_tracked(root, files, POM))
    maven = maven_version(read_tracked(root, files, WRAPPER))
    postgres = postgres_base(read_tracked(root, files, POSTGRES))
    ryuk = compiler_version(read_tracked(root, files, RYUK), RYUK, ("go_version",), "")
    gosu = compiler_version(read_tracked(root, files, GOSU), GOSU, ("builder", "go_version"), "go")
    rows = (
        ("Spring Boot parent", spring, POM),
        ("Java build version", java, POM),
        ("Maven Wrapper distribution", maven, WRAPPER),
        ("PostgreSQL runtime base image reference", postgres, POSTGRES),
        ("Reviewed Ryuk compiler", f"Go {ryuk}", RYUK),
        ("Reviewed gosu compiler", f"Go {gosu}", GOSU),
    )
    return ["", "| Fact | Value | Source |", "| --- | --- | --- |", *(
        f"| {label} | `{value}` | [`{source.name}`]({posixpath.relpath(source, OVERVIEW.parent)}) |"
        for label, value, source in rows
    ), ""]


def updated_overview(contents, table):
    lines = contents.splitlines(keepends=True)
    markers = tuple(prose_lines(contents))
    start = exactly_one([n for n, line in enumerate(markers) if line == BEGIN], OVERVIEW, BEGIN)
    end = exactly_one([n for n, line in enumerate(markers) if line == END], OVERVIEW, END)
    if start >= end:
        raise ValueError(f"{OVERVIEW}: managed section markers are out of order")
    newline = "\r\n" if lines[start].endswith("\r\n") else "\n"
    return "".join(lines[:start + 1] + [line + newline for line in table] + lines[end:])


def write_overview(path, original, updated):
    if path.resolve() != path:
        raise ValueError(f"{OVERVIEW}: cannot update a symlinked document")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(updated.encode("utf-8"))
            output.close()
            temporary.chmod(path.stat().st_mode & 0o777)
            if path.read_bytes() != original.encode("utf-8"):
                raise ValueError(f"{OVERVIEW}: changed during generation; retry with the latest text")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Refresh only the managed technology table")
    args = parser.parse_args(argv)
    try:
        tracked = tracked_paths(root)
        files = {path for path in tracked if (root / path).is_file() and (root / path).resolve().is_relative_to(root)}
        documents = {path for path in tracked if path.suffix == ".md"
                     and (path.parent == PurePosixPath(".") or path.is_relative_to("docs"))}
        contents = read_tracked(root, files, OVERVIEW)
        updated = updated_overview(contents, stack_table(root, files))
        if args.write:
            if updated != contents:
                write_overview(root / OVERVIEW, contents, updated)
                print(f"Updated the managed technology table in {OVERVIEW}.")
            else:
                print(f"The managed technology table in {OVERVIEW} is up to date.")
            return 0
        errors = navigation_errors(root, tracked, files, documents)
        if contents != updated:
            errors.append(f"{OVERVIEW}: managed technology table is stale. "
                          "Run python3 scripts/validate-documentation.py --write")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        errors = [str(error)]
    if errors:
        print("Documentation consistency violations:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print(f"Documentation consistency checks passed for {len(documents)} maintained Markdown files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
