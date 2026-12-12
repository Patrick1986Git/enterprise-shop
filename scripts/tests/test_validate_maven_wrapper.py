import importlib.util
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "validate-maven-wrapper.py"
LAUNCHER = SCRIPT.parents[1] / "mvnw"
SPEC = importlib.util.spec_from_file_location("validate_maven_wrapper", SCRIPT)
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)


class MavenWrapperPolicyTest(unittest.TestCase):
    def validate(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "maven-wrapper.properties"
            path.write_text(contents, encoding="utf-8")
            return VALIDATOR.validate(path)

    def validate_dockerfile(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Dockerfile"
            path.write_text(contents, encoding="utf-8")
            return VALIDATOR.validate_dockerfile(path)

    def valid_properties(self):
        return (
            "wrapperVersion=3.3.4\n"
            "distributionType=only-script\n"
            "distributionUrl=https://repo.maven.apache.org/maven2/org/apache/maven/"
            "apache-maven/3.10.3/apache-maven-3.10.3-bin.zip\n"
            "distributionSha256Sum=2de8fb0ea3128cf57d070602a2aa05821647943e1e09bd36f29eb1f7b2bd935d\n"
        )

    def test_accepts_reviewed_distribution_and_checksum(self):
        self.assertEqual([], self.validate(self.valid_properties()))

    def test_unix_launcher_pins_the_same_url_and_digest(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        self.assertEqual([], VALIDATOR.validate_unix_launcher(LAUNCHER))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mvnw"
            for name, pin in (("reviewedDistributionUrl", VALIDATOR.EXPECTED_DISTRIBUTION_URL),
                              ("reviewedDistributionSha256", VALIDATOR.EXPECTED_SHA256)):
                with self.subTest(name=name):
                    path.write_text(source.replace(pin, "unexpected"), encoding="utf-8")
                    self.assertIn(name, " ".join(VALIDATOR.validate_unix_launcher(path)))

    def test_rejects_missing_or_blank_checksum(self):
        missing = self.valid_properties().replace(
            f"distributionSha256Sum={VALIDATOR.EXPECTED_SHA256}\n", ""
        )
        blank = self.valid_properties().replace(VALIDATOR.EXPECTED_SHA256, "")

        self.assertIn("exactly 64 hexadecimal", " ".join(self.validate(missing)))
        self.assertIn("exactly 64 hexadecimal", " ".join(self.validate(blank)))

    def test_rejects_malformed_or_wrong_checksum(self):
        malformed = self.valid_properties().replace(VALIDATOR.EXPECTED_SHA256, "abc123")
        wrong = self.valid_properties().replace(VALIDATOR.EXPECTED_SHA256, "0" * 64)

        self.assertIn("exactly 64 hexadecimal", " ".join(self.validate(malformed)))
        self.assertIn("reviewed digest", " ".join(self.validate(wrong)))

    def test_rejects_http_distribution_url(self):
        properties = self.valid_properties().replace("https://", "http://")

        self.assertIn("must use HTTPS", " ".join(self.validate(properties)))

    def test_rejects_unreviewed_distribution_archive(self):
        properties = self.valid_properties().replace("3.10.3", "3.11.0")

        self.assertIn("reviewed archive", " ".join(self.validate(properties)))

    def test_requires_the_reviewed_maven_central_location(self):
        properties = self.valid_properties().replace("repo.maven.apache.org", "example.org")
        self.assertIn("reviewed archive", " ".join(self.validate(properties)))

    def test_rejects_obsolete_archive_and_its_previously_reviewed_digest(self):
        properties = self.valid_properties().replace("3.10.3", "3.10.1").replace(
            VALIDATOR.EXPECTED_SHA256,
            "9c1ef9174ef250a5009ed0dec97cbe8699acf7479add4e62bf7b0ea791c0adb5",
        )
        violations = " ".join(self.validate(properties))
        self.assertIn("reviewed archive", violations)
        self.assertIn("reviewed digest", violations)

    def test_rejects_approved_archive_with_obsolete_distribution_digest(self):
        properties = self.valid_properties().replace(
            VALIDATOR.EXPECTED_SHA256,
            "9c1ef9174ef250a5009ed0dec97cbe8699acf7479add4e62bf7b0ea791c0adb5",
        )
        self.assertIn("reviewed digest", " ".join(self.validate(properties)))

    def test_accepts_builder_unzip_install_before_wrapper_invocation(self):
        dockerfile = (
            "FROM eclipse-temurin:21-jdk-jammy AS builder\n"
            f"{VALIDATOR.BUILDER_UNZIP_INSTALL}\n"
            "RUN ./mvnw -B -DskipTests dependency:go-offline\n"
        )

        self.assertEqual([], self.validate_dockerfile(dockerfile))

    def test_rejects_missing_or_late_builder_unzip_install(self):
        missing = "FROM eclipse-temurin:21-jdk-jammy AS builder\nRUN ./mvnw --version\n"
        late = f"{missing}{VALIDATOR.BUILDER_UNZIP_INSTALL}\n"

        self.assertIn("install unzip", " ".join(self.validate_dockerfile(missing)))
        self.assertIn("install unzip", " ".join(self.validate_dockerfile(late)))


if __name__ == "__main__":
    unittest.main()
