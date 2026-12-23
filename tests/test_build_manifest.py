import pathlib
import sys
import types
import unittest


sys.modules.setdefault('fcntl', types.ModuleType('fcntl'))
ROOT = pathlib.Path(__file__).parents[1]


class BuildManifestTests(unittest.TestCase):
    def test_staging_excludes_python_cache(self):
        script = (ROOT / 'scripts/build_native_pkg.sh').read_text()
        self.assertIn('__pycache__', script)
        self.assertIn('*.pyc', script)

    def test_package_version_matches_model_and_version_file(self):
        model = (ROOT / 'ports/security/opensslvpnclient/src/opnsense/mvc/app/'
                 'models/OPNsense/Opensslvpnclient/General.xml').read_text()
        version = (ROOT / 'ports/security/opensslvpnclient/src/opnsense/version/'
                   'opensslvpnclient').read_text()
        self.assertIn('<version>2.0.2</version>', model)
        self.assertIn('"product_version": "2.0.2"', version)

    def test_build_generates_release_metadata_and_updater(self):
        script = (ROOT / 'scripts/build_native_pkg.sh').read_text()
        self.assertIn('pkg-version.txt', script)
        self.assertIn('version.json', script)
        self.assertIn('opensslvpnclient-update', script)
        self.assertIn('scripts/update.sh', script)
        self.assertIn('product_version', script)

    def test_build_uses_portable_pkg_lookup(self):
        script = (ROOT / 'scripts/build_native_pkg.sh').read_text()
        self.assertIn('command -v pkg', script)
        self.assertNotIn('/usr/local/sbin/pkg', script)

    def test_release_installer_installs_updater_from_package(self):
        installer = (ROOT / 'scripts/install.sh').read_text()
        self.assertIn('opensslvpnclient-update', installer)
        self.assertIn('"$PKG_BIN" add -f', installer)
        self.assertNotIn('pkg install os-openconnect', installer)

    def test_release_installers_keep_pkg_binary_and_file_names_separate(self):
        for name in ('install.sh', 'update.sh'):
            script = (ROOT / 'scripts' / name).read_text()
            self.assertIn('PKG_BIN=', script)
            self.assertIn('PKG_FILE=', script)
            self.assertNotRegex(script, r'(?m)^PKG=')
            self.assertNotIn('$WORK/$PKG"', script)

    def test_release_installers_retry_and_verify_downloads(self):
        for name in ('install.sh', 'update.sh'):
            script = (ROOT / 'scripts' / name).read_text()
            self.assertIn('fetch_quietly()', script)
            self.assertIn('curl -4 -fsSL --http1.1 --retry 5', script)
            self.assertIn('Checksum metadata is unavailable', script)

    def test_release_installers_restart_configd_with_rc_script(self):
        for name in ('install.sh', 'update.sh'):
            script = (ROOT / 'scripts' / name).read_text()
            self.assertNotIn('configctl configd restart', script)
            self.assertIn('/usr/local/etc/rc.d/configd restart', script)

    def test_readme_documents_v2_product_not_v1_overlay(self):
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertIn('VPN -> OpenSSL VPN Client', readme)
        self.assertIn('opensslvpnclient-update', readme)
        self.assertIn('os-opensslvpnclient', readme)
        self.assertNotIn('本方案是对官方单实例插件 os-openconnect 的重度定制版', readme)
        self.assertNotIn('releases/download/v1.2.6', readme)


if __name__ == '__main__':
    unittest.main()
