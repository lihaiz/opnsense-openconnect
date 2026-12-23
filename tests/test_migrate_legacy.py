import importlib.util
import pathlib
import sys
import types
import unittest
import xml.etree.ElementTree as ET


fcntl_stub = types.ModuleType('fcntl')
fcntl_stub.LOCK_EX = 2
fcntl_stub.LOCK_UN = 8
fcntl_stub.flock = lambda *_args, **_kwargs: None
sys.modules.setdefault('fcntl', fcntl_stub)

PATH = pathlib.Path(__file__).parents[1] / (
    'ports/security/opensslvpnclient/src/opnsense/scripts/'
    'OPNsense/Opensslvpnclient/migrate_legacy.py'
)
SPEC = importlib.util.spec_from_file_location('migrate_legacy', PATH)
migrate_legacy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(migrate_legacy)


class MigrationTests(unittest.TestCase):
    def test_copies_whole_subtree_and_preserves_uuid(self):
        root = ET.fromstring(
            '<opnsense><OPNsense><openconnect><instances>'
            '<instance uuid="keep-me"><interface>ocvpn1</interface>'
            '<gateway_interface>1</gateway_interface></instance>'
            '</instances></openconnect></OPNsense></opnsense>'
        )
        changed, _ = migrate_legacy.migrate(root)
        self.assertTrue(changed)
        node = root.find('OPNsense/opensslvpnclient/instances/instance')
        self.assertEqual(node.get('uuid'), 'keep-me')
        self.assertEqual(node.findtext('interface'), 'ocvpn1')
        self.assertEqual(node.findtext('gateway_interface'), '1')
        # Keep the old nodes for safe rollback.
        self.assertIsNotNone(root.find('OPNsense/openconnect'))

    def test_does_not_overwrite_existing_plugin_data(self):
        root = ET.fromstring(
            '<opnsense><OPNsense><openconnect><instances>'
            '<instance uuid="old" /></instances></openconnect>'
            '<opensslvpnclient><instances><instance uuid="current" />'
            '</instances></opensslvpnclient></OPNsense></opnsense>'
        )
        changed, _ = migrate_legacy.migrate(root)
        self.assertFalse(changed)
        self.assertEqual(
            root.find('OPNsense/opensslvpnclient/instances/instance').get('uuid'),
            'current')

    def test_empty_installer_node_is_not_existing_data(self):
        root = ET.fromstring(
            '<opnsense><OPNsense><openconnect><instances>'
            '<instance uuid="keep-me"><interface>ocvpn1</interface>'
            '</instance></instances></openconnect>'
            '<opensslvpnclient><instances /></opensslvpnclient>'
            '</OPNsense></opnsense>'
        )
        changed, _ = migrate_legacy.migrate(root)
        self.assertTrue(changed)
        self.assertEqual(
            root.find('OPNsense/opensslvpnclient/instances/instance').get('uuid'),
            'keep-me')
        self.assertEqual(
            len(root.findall('OPNsense/opensslvpnclient')), 1)

    def test_missing_gateway_is_added_for_legacy_rule(self):
        root = ET.fromstring(
            '<opnsense><OPNsense>'
            '<openconnect><instances><instance uuid="keep-me">'
            '<name>home</name><interface>ocvpn1</interface>'
            '</instance></instances></openconnect>'
            '<Firewall><Filter><rule uuid="r1"><gateway>OPENCONNECT home_GW</gateway>'
            '</rule></Filter></Firewall>'
            '</OPNsense></opnsense>'
        )
        changed, message = migrate_legacy.migrate(root)
        self.assertTrue(changed)
        self.assertIn('1 compatibility gateway', message)
        gateway = root.find("OPNsense/gateways/gateway_item")
        self.assertEqual(gateway.findtext('name'), 'OPENCONNECT home_GW')
        self.assertEqual(gateway.findtext('interface'), 'ocvpn1')
        self.assertEqual(gateway.findtext('gateway'), '')
        self.assertEqual(gateway.findtext('monitor_disable'), '1')
        self.assertTrue(gateway.get('uuid'))
        changed, _ = migrate_legacy.migrate(root)
        self.assertFalse(changed)
        self.assertEqual(len(root.findall('OPNsense/gateways/gateway_item')), 1)

    def test_existing_gateway_is_not_overwritten(self):
        root = ET.fromstring(
            '<opnsense><OPNsense>'
            '<openconnect><instances><instance uuid="keep-me">'
            '<name>home</name><interface>ocvpn1</interface>'
            '</instance></instances></openconnect>'
            '<opensslvpnclient><instances><instance uuid="current" /></instances>'
            '</opensslvpnclient>'
            '<Firewall><Filter><rule><gateway>OPENCONNECT home_GW</gateway></rule>'
            '</Filter></Firewall>'
            '<gateways><gateway_item uuid="mine"><name>OPENCONNECT home_GW</name>'
            '<interface>custom</interface></gateway_item></gateways>'
            '</OPNsense></opnsense>'
        )
        changed, _ = migrate_legacy.migrate(root)
        self.assertFalse(changed)
        self.assertEqual(len(root.findall('OPNsense/gateways/gateway_item')), 1)
        self.assertEqual(root.findtext('OPNsense/gateways/gateway_item/interface'), 'custom')


if __name__ == '__main__':
    unittest.main()
