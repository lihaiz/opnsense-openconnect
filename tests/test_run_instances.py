import importlib.util
import os
import pathlib
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET


# The manager targets FreeBSD. These pure-logic tests run on Windows too, so
# provide only the lock API imported at module load; no lock is exercised.
fcntl_stub = types.ModuleType('fcntl')
fcntl_stub.LOCK_EX = 2
fcntl_stub.LOCK_UN = 8
fcntl_stub.flock = lambda *_args, **_kwargs: None
sys.modules.setdefault('fcntl', fcntl_stub)

MODULE_PATH = pathlib.Path(__file__).parents[1] / 'pkg/custom/run_instances.py'
SPEC = importlib.util.spec_from_file_location('run_instances', MODULE_PATH)
manager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(manager)


def row(pid, ppid, command, pgid=None, sid=None):
    return {'pid': pid, 'ppid': ppid, 'pgid': pgid or pid,
            'sid': sid or pid, 'command': command}


OPENCONNECT = '/usr/local/sbin/openconnect'
RUNNER = manager.RUNNER
CONF = '/usr/local/etc/openconnect/ocvpn1.conf'


class ProcessIdentityTests(unittest.TestCase):
    def setUp(self):
        self.inst = {'iface': 'ocvpn1', 'protocol': 'anyconnect'}

    def test_exact_process_chain_is_clean(self):
        rows = [
            row(100, 1, 'daemon: openconnect-ocvpn1[100] (daemon)'),
            row(101, 100, '%s ocvpn1' % RUNNER),
            row(102, 101, '%s --config=%s https://vpn.example' % (OPENCONNECT, CONF)),
        ]
        self.assertEqual(manager.instance_processes(self.inst, rows), {
            'supervisor': {100}, 'runner': {101}, 'client': {102}})
        self.assertTrue(manager.instance_clean(self.inst, rows))

    def test_duplicate_clients_are_not_clean(self):
        rows = [
            row(100, 1, 'daemon: openconnect-ocvpn1[100] (daemon)'),
            row(101, 100, '%s ocvpn1' % RUNNER),
            row(102, 101, '%s --config=%s https://vpn.example' % (OPENCONNECT, CONF)),
            row(202, 1, '%s --config=%s https://vpn.example' % (OPENCONNECT, CONF)),
        ]
        self.assertFalse(manager.instance_clean(self.inst, rows))
        self.assertEqual(manager.instance_processes(self.inst, rows)['client'], {102, 202})

    def test_similar_interface_is_not_claimed(self):
        rows = [
            row(102, 1, '%s --config=%s https://vpn.example' % (
                OPENCONNECT, '/usr/local/etc/openconnect/ocvpn10.conf')),
            row(103, 1, '%s ocvpn10' % RUNNER),
        ]
        self.assertEqual(manager.instance_processes(self.inst, rows), {
            'supervisor': set(), 'runner': set(), 'client': set()})

    def test_legacy_daemon_is_found_from_runner_parent(self):
        rows = [
            row(100, 1, 'daemon: run-instance.sh[100] (daemon)'),
            row(101, 100, '%s ocvpn1' % RUNNER),
        ]
        self.assertEqual(manager.instance_processes(self.inst, rows)['supervisor'], {100})

    def test_parse_process_table_preserves_command_spaces(self):
        rows = manager.parse_process_table(
            ' 10  1  10  10 daemon: openconnect-ocvpn1[10] (daemon)\n')
        self.assertEqual(rows[0]['command'], 'daemon: openconnect-ocvpn1[10] (daemon)')

    def test_unispoke_requires_exact_vpn_name_option(self):
        inst = {'iface': 'ocvpn1', 'protocol': 'secoclient'}
        good = row(102, 1, '%s -vpn -vpn-name ocvpn1 -mss 1200' %
                   manager.UNISPOKE_BIN)
        wrong = row(103, 1, '%s -vpn -vpn-name ocvpn10 -mss 1200' %
                    manager.UNISPOKE_BIN)
        self.assertIn('client', manager.classify_process(good, inst))
        self.assertNotIn('client', manager.classify_process(wrong, inst))

    def test_signal_names_are_real_python_signals(self):
        sent = []
        original = manager.os.kill
        manager.os.kill = lambda pid, value: sent.append((pid, value))
        try:
            manager._signal(1234, 'TERM')
        finally:
            manager.os.kill = original
        self.assertEqual(sent, [(1234, manager.signal.SIGTERM)])

    @unittest.skipUnless(hasattr(manager.signal, 'SIGKILL'),
                         'SIGKILL is not exposed on this platform')
    def test_kill_signal_name_is_mapped(self):
        sent = []
        original = manager.os.kill
        manager.os.kill = lambda pid, value: sent.append((pid, value))
        try:
            manager._signal(1234, 'KILL')
        finally:
            manager.os.kill = original
        self.assertEqual(sent, [(1234, manager.signal.SIGKILL)])

    def test_missing_signal_name_is_not_silent(self):
        with self.assertRaises(RuntimeError):
            manager._signal(1234, 'NOT_A_SIGNAL')

    def test_pid_probe_treats_zombie_as_gone(self):
        calls = []
        original = manager.run
        manager.run = lambda argv: calls.append(argv) or type(
            'Result', (), {'stdout': ' PID STAT\n 1234 Z\n'})()
        try:
            self.assertFalse(manager._pid_alive(1234))
        finally:
            manager.run = original
        self.assertEqual(calls, [['/bin/ps', '-p', '1234', '-o', 'pid,stat', '-ww']])


class ConfigurationTests(unittest.TestCase):
    def base(self, **changes):
        value = {
            'iface': 'ocvpn1', 'server': 'vpn.example:443', 'user': 'user',
            'password': 'secret', 'servercert': '', 'clientcertificate': '',
            'tokenmode': '', 'tokensecret': '', 'group': '', 'mode': '',
            'transport': '', 'hash': 'sha256', 'protocol': 'anyconnect',
        }
        value.update(changes)
        return value

    def test_rejects_shell_and_path_interface(self):
        for iface in ('ocvpn1;id', '../ocvpn1', 'ocvpn1\nid', '1ocvpn'):
            with self.subTest(iface=iface), self.assertRaises(manager.ConfigError):
                manager.validate_instance(self.base(iface=iface))

    def test_rejects_control_characters_and_bad_server(self):
        for field, value in (('user', 'x\nroot'),
                             ('server', 'https://vpn.example'),
                             ('password', 'x\x00y')):
            with self.subTest(field=field), self.assertRaises(manager.ConfigError):
                manager.validate_instance(self.base(**{field: value}))

    def test_password_may_contain_tab_but_not_newline(self):
        manager.validate_instance(self.base(password='a\tb'))
        with self.assertRaises(manager.ConfigError):
            manager.validate_instance(self.base(password='a\nb'))

    def test_duplicate_interface_is_rejected(self):
        root = ET.Element('opnsense')
        opnsense = ET.SubElement(root, 'OPNsense')
        openconnect = ET.SubElement(opnsense, 'openconnect')
        instances = ET.SubElement(openconnect, 'instances')
        for _ in range(2):
            node = ET.SubElement(instances, 'instance')
            ET.SubElement(node, 'interface').text = 'ocvpn1'
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'config.xml'
            ET.ElementTree(root).write(path)
            with self.assertRaises(manager.ConfigError):
                manager.load_instances(str(path))


class InterfaceCleanupTests(unittest.TestCase):
    def test_start_destroys_only_configured_interface(self):
        calls = []
        original = manager.destroy_interface
        manager.destroy_interface = lambda iface: calls.append(iface)
        try:
            manager.ensure_tun({'iface': 'ocvpn1'})
        finally:
            manager.destroy_interface = original
        self.assertEqual(calls, ['ocvpn1'])

    def test_legacy_cleanup_keeps_addressed_interface(self):
        calls = []
        originals = (manager.process_table, manager.terminate,
                     manager.interface_is_empty, manager.destroy_interface)
        manager.process_table = lambda: []
        manager.terminate = lambda *_args, **_kwargs: None
        manager.interface_is_empty = lambda iface: False
        manager.destroy_interface = lambda iface: calls.append(iface)
        try:
            manager.cleanup_legacy()
        finally:
            (manager.process_table, manager.terminate,
             manager.interface_is_empty, manager.destroy_interface) = originals
        self.assertEqual(calls, [])


class NatTests(unittest.TestCase):
    def make_root(self):
        root = ET.Element('opnsense')
        snat = ET.SubElement(ET.SubElement(ET.SubElement(ET.SubElement(
            root, 'OPNsense'), 'Firewall'), 'Filter'), 'snatrules')
        return root, snat

    def rule(self, snat, uuid, interface, description):
        node = ET.SubElement(snat, 'rule', uuid=uuid)
        for tag, value in (('interface', interface),
                           ('description', description)):
            child = ET.SubElement(node, tag)
            child.text = value
        return node

    def test_user_rule_is_never_modified_or_removed(self):
        root, snat = self.make_root()
        user_rule = self.rule(snat, 'user-uuid', 'ocvpn1', 'my policy')
        changed = manager.reconcile_nat(
            root, [], {'ocvpn1': {'192.168.31.0/24'}}, '192.168.30.0/24')
        self.assertTrue(changed)
        self.assertIn(user_rule, list(snat))
        self.assertEqual(user_rule.find('interface').text, 'ocvpn1')
        self.assertEqual(len(snat.findall('rule')), 2)
        owned = [r for r in snat.findall('rule')
                 if r.get('uuid') == 'ocvpn-ocvpn1']
        self.assertEqual(len(owned), 1)
        self.assertEqual(owned[0].find('destination_net').text,
                         '192.168.31.0/24')

    def test_only_owned_stale_rule_is_removed(self):
        root, snat = self.make_root()
        owned = self.rule(snat, 'ocvpn-ocvpn1', 'ocvpn1',
                          manager.nat_desc('ocvpn1'))
        user_rule = self.rule(snat, 'user-uuid', 'ocvpn1', 'my policy')
        manager.reconcile_nat(root, [], {}, '192.168.30.0/24')
        self.assertNotIn(owned, list(snat))
        self.assertIn(user_rule, list(snat))

    def test_similar_description_is_not_owned(self):
        root, snat = self.make_root()
        user_rule = self.rule(snat, 'user-uuid', 'ocvpn1',
                              manager.nat_desc('ocvpn1') + ' extra')
        manager.reconcile_nat(root, [], {}, '192.168.30.0/24')
        self.assertIn(user_rule, list(snat))


class EgressNatTests(unittest.TestCase):
    def make_root(self, gateway_interface='1'):
        root = ET.Element('opnsense')
        # The flag lives on the plugin's instance record, never on the
        # generated interface node (plugins_interfaces() would overwrite it).
        opnsense = ET.SubElement(root, 'OPNsense')
        openconnect = ET.SubElement(opnsense, 'openconnect')
        instances = ET.SubElement(openconnect, 'instances')
        instance = ET.SubElement(instances, 'instance', uuid='i1')
        ET.SubElement(instance, 'interface').text = 'ocvpn1'
        ET.SubElement(instance, 'gateway_interface').text = gateway_interface
        snat = ET.SubElement(ET.SubElement(ET.SubElement(
            opnsense, 'Firewall'), 'Filter'), 'snatrules')
        return root, snat

    def rules(self, snat):
        return {rule.get('uuid'): rule for rule in snat.findall('rule')}

    def test_egress_rule_added_when_tunnel_is_a_policy_gateway(self):
        root, snat = self.make_root('1')
        changed = manager.reconcile_nat(
            root, [], {'ocvpn1': {'192.168.31.0/24'}}, '192.168.30.0/24')
        self.assertTrue(changed)
        found = self.rules(snat)
        self.assertIn('ocvpn-ocvpn1', found)
        self.assertIn('ocvpn-egress-ocvpn1', found)
        egress = found['ocvpn-egress-ocvpn1']
        self.assertEqual(egress.find('destination_net').text, 'any')
        self.assertEqual(egress.find('interface').text, 'ocvpn1')
        self.assertEqual(egress.find('source_net').text, '192.168.30.0/24')
        self.assertEqual(egress.find('description').text,
                         manager.egress_nat_desc('ocvpn1'))

    def test_no_egress_rule_without_policy_gateway(self):
        root, snat = self.make_root('0')
        manager.reconcile_nat(
            root, [], {'ocvpn1': {'192.168.31.0/24'}}, '192.168.30.0/24')
        self.assertNotIn('ocvpn-egress-ocvpn1', self.rules(snat))

    def test_egress_rule_removed_when_gateway_disabled(self):
        root, snat = self.make_root('1')
        manager.reconcile_nat(
            root, [], {'ocvpn1': {'192.168.31.0/24'}}, '192.168.30.0/24')
        node = root.find('OPNsense/openconnect/instances/instance/gateway_interface')
        node.text = '0'
        manager.reconcile_nat(
            root, [], {'ocvpn1': {'192.168.31.0/24'}}, '192.168.30.0/24')
        self.assertNotIn('ocvpn-egress-ocvpn1', self.rules(snat))
        self.assertIn('ocvpn-ocvpn1', self.rules(snat))

    def test_interface_node_flag_is_ignored(self):
        """A stale interface-node flag must not be mistaken for the opt-in."""
        root, snat = self.make_root('0')
        interface = ET.SubElement(ET.SubElement(root, 'interfaces'), 'ocvpn1')
        ET.SubElement(interface, 'gateway_interface').text = '1'
        manager.reconcile_nat(
            root, [], {'ocvpn1': {'192.168.31.0/24'}}, '192.168.30.0/24')
        self.assertNotIn('ocvpn-egress-ocvpn1', self.rules(snat))

    def test_empty_interface_uses_runtime_assigned_name(self):
        """The PHP runtime derives ocvpn1 when the GUI interface is blank."""
        root, snat = self.make_root('1')
        root.find('OPNsense/openconnect/instances/instance/interface').text = ''
        manager.reconcile_nat(
            root, [], {'ocvpn1': {'192.168.31.0/24'}}, '192.168.30.0/24')
        self.assertIn('ocvpn-egress-ocvpn1', self.rules(snat))

    def test_user_rule_with_any_destination_is_never_claimed(self):
        root, snat = self.make_root('1')
        user_rule = ET.SubElement(snat, 'rule', uuid='user-uuid')
        for tag, value in (('interface', 'ocvpn1'),
                           ('description', 'my own masq'),
                           ('destination_net', 'any')):
            ET.SubElement(user_rule, tag).text = value
        manager.reconcile_nat(
            root, [], {'ocvpn1': {'192.168.31.0/24'}}, '192.168.30.0/24')
        self.assertIn(user_rule, list(snat))
        self.assertEqual(user_rule.find('description').text, 'my own masq')


class ConfigWriteTests(unittest.TestCase):
    def test_empty_config_is_never_overwritten(self):
        with self.assertRaises(RuntimeError):
            manager.parse_config_bytes(b'')
        self.assertEqual(manager.parse_config_bytes(b'<opnsense />').tag,
                         'opnsense')

    def test_config_lock_uses_binary_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'config.xml'
            path.write_text('<opnsense />')
            with manager.ConfigLock(str(path)) as handle:
                self.assertIsInstance(handle.read(1), bytes)
                os.fsync(handle.fileno())


class QuarantineTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.rc = pathlib.Path(self.directory.name) / 'rc.d'
        self.disabled = pathlib.Path(self.directory.name) / 'disabled'
        self.rc.mkdir()
        self.originals = (manager.RCDIR, manager.RCDIR_DISABLED)
        manager.RCDIR = str(self.rc)
        manager.RCDIR_DISABLED = str(self.disabled)
        self.addCleanup(self.restore)

    def restore(self):
        manager.RCDIR, manager.RCDIR_DISABLED = self.originals

    def script(self, name, provide=True, mode=0o755):
        path = self.rc / name
        body = '#!/bin/sh\n'
        if provide:
            body += '# PROVIDE: opnsense-openconnect\n'
        path.write_text(body)
        path.chmod(mode)
        return path

    def test_timestamped_and_numbered_backups_are_quarantined(self):
        for name in ('opnsense-openconnect.bak-20261113130523',
                     'opnsense-openconnect.bak2-20261113130844',
                     'opnsense-openconnect.bak3-20261113131437',
                     'opnsense-openconnect.old'):
            self.script(name)
        self.script('opnsense-openconnect')
        moved = manager.quarantine_duplicate_rc_scripts()
        self.assertEqual(sorted(moved), [
            'opnsense-openconnect.bak-20261113130523',
            'opnsense-openconnect.bak2-20261113130844',
            'opnsense-openconnect.bak3-20261113131437',
            'opnsense-openconnect.old'])
        self.assertEqual(sorted(p.name for p in self.rc.iterdir()),
                         ['opnsense-openconnect'])
        # Nothing is deleted: the backups remain available for the operator.
        self.assertEqual(len(list(self.disabled.iterdir())), 4)

    def test_non_executable_and_unrelated_files_are_kept(self):
        # Windows has no execute bit: os.access(X_OK) is true for every
        # existing file, so the permission gate can only be asserted on POSIX.
        created = 2
        if os.name == 'posix':
            self.script('opnsense-openconnect.bak-1', mode=0o644)
            created += 1
        self.script('opnsense-openconnect.bak-2', provide=False)
        self.script('openvpn.bak-1')
        self.assertEqual(manager.quarantine_duplicate_rc_scripts(), [])
        self.assertEqual(len(list(self.rc.iterdir())), created)


class NatRefreshTests(unittest.TestCase):
    def test_nat_action_skips_validation_and_only_refreshes(self):
        calls = []
        originals = (manager.load_instances, manager.sync_nat,
                     manager.reload_filter,
                     manager.quarantine_duplicate_rc_scripts,
                     manager.cleanup_legacy,
                     manager.cleanup_stale_supervisors)
        manager.load_instances = lambda **kwargs: calls.append(
            ('load', kwargs.get('validate'))) or []
        manager.sync_nat = lambda instances: calls.append(('sync',)) or True
        manager.reload_filter = lambda: calls.append(('reload',))
        manager.quarantine_duplicate_rc_scripts = lambda: calls.append(
            ('quarantine',)) or []
        manager.cleanup_legacy = lambda: calls.append(('legacy',))
        manager.cleanup_stale_supervisors = lambda: calls.append(('stale',))
        try:
            self.assertEqual(manager._run_action('nat'), 0)
        finally:
            (manager.load_instances, manager.sync_nat, manager.reload_filter,
             manager.quarantine_duplicate_rc_scripts, manager.cleanup_legacy,
             manager.cleanup_stale_supervisors) = originals
        # A background refresh must never start, stop or kill anything.
        self.assertEqual(calls, [('load', False), ('quarantine',),
                                 ('sync',), ('reload',)])

    def test_nat_action_does_not_reload_when_nothing_changed(self):
        calls = []
        originals = (manager.load_instances, manager.sync_nat,
                     manager.reload_filter)
        manager.load_instances = lambda **_kwargs: []
        manager.sync_nat = lambda instances: False
        manager.reload_filter = lambda: calls.append('reload')
        try:
            self.assertEqual(manager._run_action('nat'), 0)
        finally:
            (manager.load_instances, manager.sync_nat,
             manager.reload_filter) = originals
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
