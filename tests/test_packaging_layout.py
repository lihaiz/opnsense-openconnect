import pathlib
import re
import unittest
import xml.etree.ElementTree as ET


ROOT = pathlib.Path(__file__).parents[1]
SRC = ROOT / 'ports/security/opensslvpnclient/src'


class PackagingLayoutTests(unittest.TestCase):
    def test_package_does_not_own_official_openconnect_paths(self):
        forbidden = (
            'etc/inc/plugins.inc.d/openconnect.inc',
            'etc/rc.d/opnsense-openconnect',
            'mvc/app/controllers/OPNsense/Openconnect/',
            'service/conf/actions.d/actions_openconnect.conf',
            'service/templates/OPNsense/Openconnect/',
            'scripts/OPNsense/Openconnect/',
        )
        for path in SRC.rglob('*'):
            if not path.is_file():
                continue
            relative = path.relative_to(SRC).as_posix()
            for needle in forbidden:
                self.assertNotIn(needle, '/' + relative + '/')

    def test_all_php_namespaces_are_independent(self):
        for path in SRC.rglob('*.php'):
            text = path.read_text(encoding='utf-8')
            self.assertNotRegex(text, r'OPNsense\\Openconnect(?:\\|;)')

    def test_model_mount_and_protocols(self):
        model = SRC / 'opnsense/mvc/app/models/OPNsense/Opensslvpnclient/General.xml'
        root = ET.parse(model).getroot()
        self.assertEqual(root.findtext('mount'), '//OPNsense/opensslvpnclient')
        protocols = root.findall('.//protocol/OptionValues/*')
        self.assertIn('secoclient', {node.tag for node in protocols})
        self.assertNotIn('univpn', {node.tag for node in protocols})

    def test_hooks_use_plugin_prefix(self):
        hook = SRC / 'etc/inc/plugins.inc.d/opensslvpnclient.inc'
        functions = set(re.findall(r'^function\s+(\w+)', hook.read_text(), re.M))
        self.assertIn('opensslvpnclient_interfaces', functions)
        self.assertIn('opensslvpnclient_services', functions)
        self.assertFalse(any(name.startswith('openconnect_') for name in functions))

    def test_release_paths_share_a_namespace(self):
        manager = (SRC / 'opnsense/scripts/OPNsense/Opensslvpnclient/run_instances.py').read_text()
        self.assertIn("'/usr/local/etc/opensslvpnclient'", manager)
        self.assertIn("'/var/run/opensslvpnclient.pid'", manager)
        self.assertIn("OPNsense/opensslvpnclient/instances", manager)
        self.assertIn("'opensslvpnclient-%s'", manager)

    def test_manager_never_cleans_official_openconnect_processes(self):
        manager = (SRC / 'opnsense/scripts/OPNsense/Opensslvpnclient/'
                   'run_instances.py').read_text()
        self.assertNotIn('cleanup_legacy', manager)
        self.assertNotIn('/Openconnect/', manager)
        self.assertNotIn('/openconnect.conf', manager)
        self.assertIn('/OPNsense/Opensslvpnclient/run-instance.sh', manager)

    def test_actions_propagate_failures(self):
        actions = (SRC / 'opnsense/service/conf/actions.d/'
                   'actions_opensslvpnclient.conf').read_text()
        self.assertNotIn('; echo OK', actions)
        self.assertIn('run_instances.py sync && echo OK', actions)
        self.assertIn('run_instances.py nat && echo OK', actions)

    def test_service_controller_overrides_reconfigure(self):
        controller = (
            SRC / 'opnsense/mvc/app/controllers/OPNsense/'
            'Opensslvpnclient/Api/ServiceController.php').read_text()
        self.assertIn('public function reconfigureAction()', controller)
        self.assertIn("configdRun('opensslvpnclient sync')", controller)
        self.assertNotRegex(controller, r'\$this->reconfigure\(\)')

    def test_service_status_supports_multi_instance_model(self):
        controller = (
            SRC / 'opnsense/mvc/app/controllers/OPNsense/'
            'Opensslvpnclient/Api/ServiceController.php').read_text()
        # An empty internalServiceEnabled makes the base statusAction throw.
        self.assertNotIn("$internalServiceEnabled = '';", controller)
        self.assertIn('protected function serviceEnabled()', controller)
        self.assertIn('instances->instance->iterateItems()', controller)
        self.assertIn('public function statusAction()', controller)
        self.assertIn(r'running as pid [0-9]+', controller)


class SyntaxTests(unittest.TestCase):
    def test_python_sources_compile(self):
        for path in SRC.rglob('*.py'):
            with self.subTest(path=path.relative_to(SRC)):
                compile(path.read_text(encoding='utf-8'), str(path), 'exec')


if __name__ == '__main__':
    unittest.main()
