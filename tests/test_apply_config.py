import importlib.util
import os
import pathlib
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET


fcntl_stub = types.ModuleType('fcntl')
fcntl_stub.LOCK_EX = 2
fcntl_stub.LOCK_UN = 8
fcntl_stub.flock = lambda *_args, **_kwargs: None
sys.modules.setdefault('fcntl', fcntl_stub)

LEGACY_PATH = pathlib.Path(__file__).parents[1] / 'pkg/apply_config.py'
NEW_PATH = pathlib.Path(__file__).parents[1] / (
    'ports/security/opensslvpnclient/src/opnsense/scripts/'
    'OPNsense/Opensslvpnclient/migrate_legacy.py'
)


@unittest.skipUnless(LEGACY_PATH.exists(),
                     'legacy v1 installer is not part of the v2 source archive')
class ApplyConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            'apply_config', LEGACY_PATH)
        cls.apply_config = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.apply_config)

    def test_empty_file_is_rejected_before_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'config.xml'
            path.write_bytes(b'')
            with open(path, 'r+b') as handle:
                with self.assertRaises(RuntimeError):
                    self.apply_config.parse_locked(handle, 'config.xml')

    def test_locked_write_keeps_valid_xml(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'config.xml'
            path.write_text('<opnsense><OPNsense /></opnsense>')
            with open(path, 'r+b') as handle:
                original, root = self.apply_config.parse_locked(
                    handle, 'config.xml')
                self.apply_config.find_or_create(
                    root, 'OPNsense').set('version', '1.2.6')
                self.apply_config.write_locked(handle, original, root)
                os.fsync(handle.fileno())
            parsed = ET.parse(path).getroot()
            self.assertEqual(parsed.find('OPNsense').get('version'), '1.2.6')

    def test_migrates_legacy_interface_gateway_flag(self):
        root = ET.fromstring(
            '<opnsense><interfaces><ocvpn1><gateway_interface>1'
            '</gateway_interface></ocvpn1></interfaces>'
            '<OPNsense><openconnect><instances><instance>'
            '<interface /></instance></instances></openconnect></OPNsense>'
            '</opnsense>')
        self.assertTrue(self.apply_config.migrate_gateway_opt_in(root))
        self.assertEqual(
            root.findtext('OPNsense/openconnect/instances/instance/gateway_interface'),
            '1')

    def test_migration_keeps_explicit_new_value(self):
        root = ET.fromstring(
            '<opnsense><interfaces><ocvpn1><gateway_interface>1'
            '</gateway_interface></ocvpn1></interfaces>'
            '<OPNsense><openconnect><instances><instance>'
            '<interface>ocvpn1</interface><gateway_interface>0</gateway_interface>'
            '</instance></instances></openconnect></OPNsense></opnsense>')
        self.assertFalse(self.apply_config.migrate_gateway_opt_in(root))
        self.assertEqual(
            root.findtext('OPNsense/openconnect/instances/instance/gateway_interface'),
            '0')


if __name__ == '__main__':
    unittest.main()
