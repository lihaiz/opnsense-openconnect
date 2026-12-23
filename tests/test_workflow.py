import pathlib
import unittest


ROOT = pathlib.Path(__file__).parents[1]
WORKFLOW = ROOT / '.github/workflows/build-package.yml'


class WorkflowTests(unittest.TestCase):
    def test_workflow_builds_and_publishes_tagged_packages(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn('vmactions/freebsd-vm@v1', text)
        self.assertIn('python3 -m unittest discover -s tests -v', text)
        self.assertIn('refs/tags/v*) VERSION="${GITHUB_REF#refs/tags/v}"', text)
        self.assertIn('env VERSION="$VERSION" sh scripts/build_native_pkg.sh',
                      text)
        self.assertNotIn('VERSION=2.0.1 sh scripts/build_native_pkg.sh', text)
        self.assertIn('actions/upload-artifact@v4', text)
        self.assertIn("startsWith(github.ref, 'refs/tags/v')", text)
        self.assertIn('softprops/action-gh-release@v2', text)
        for asset in ('os-opensslvpnclient-*.pkg',
                      'os-opensslvpnclient-*.pkg.sha256',
                      'install.sh', 'pkg-version.txt', 'version.json'):
            self.assertIn(asset, text)


if __name__ == '__main__':
    unittest.main()
