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

MODULE_PATH = pathlib.Path(__file__).parents[1] / 'pkg/apply_config.py'
SPEC = importlib.util.spec_from_file_location('apply_config', MODULE_PATH)
apply_config = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(apply_config)


class ApplyConfigTests(unittest.TestCase):
    def test_empty_file_is_rejected_before_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'config.xml'
            path.write_bytes(b'')
            with open(path, 'r+b') as handle:
                with self.assertRaises(RuntimeError):
                    apply_config.parse_locked(handle, 'config.xml')

    def test_locked_write_keeps_valid_xml(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'config.xml'
            path.write_text('<opnsense><OPNsense /></opnsense>')
            with open(path, 'r+b') as handle:
                original, root = apply_config.parse_locked(handle, 'config.xml')
                apply_config.find_or_create(root, 'OPNsense').set('version', '1.2.5')
                apply_config.write_locked(handle, original, root)
                os.fsync(handle.fileno())
            parsed = ET.parse(path).getroot()
            self.assertEqual(parsed.find('OPNsense').get('version'), '1.2.5')


if __name__ == '__main__':
    unittest.main()
