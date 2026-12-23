#!/usr/local/bin/python3
"""Multi-instance OpenConnect manager for OPNsense.

Every configured instance owns one supervised client. Process identity is
verified from the live process table instead of trusting a reusable PID file.
This makes duplicate sessions, stale PID files and interrupted restarts
recoverable without broad ``pkill`` patterns.

Usage: run_instances.py (start|stop|restart|sync|status)
"""
import fcntl
import glob
import io
import ipaddress
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

CONFDIR = '/usr/local/etc/openconnect'
RUNDIR = '/var/run'
RCDIR = '/usr/local/etc/rc.d'
RCDIR_DISABLED = '/usr/local/etc/rc.d.disabled-openconnect-backups'
RC_SCRIPT = os.path.join(RCDIR, 'opnsense-openconnect')
RUNNER = '/usr/local/opnsense/scripts/OPNsense/Openconnect/run-instance.sh'
VPNC = '/usr/local/opnsense/scripts/OPNsense/Openconnect/vpnc-instance.sh'
BIN = '/usr/local/sbin/openconnect'
UNISPOKE_BIN = '/usr/local/sbin/unispoke'
UNISPOKE_RUNNER = '/usr/local/opnsense/scripts/OPNsense/Openconnect/run-unispoke.sh'
CONFIG_XML = '/conf/config.xml'
SERVICE_PIDFILE = '/var/run/openconnect.pid'
MANAGER_LOCK = '/var/run/openconnect-manager.lock'
DAEMON = '/usr/sbin/daemon'

IFACE_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,14}$')
SAFE_VALUE_RE = re.compile(r'^[^\x00-\x1f\x7f]*$')
PASSWORD_RE = re.compile(r'^[^\x00\r\n]*$')
SERVER_RE = re.compile(r'^\[[0-9A-Fa-f:.]{2,45}\](?::[0-9]{1,5})?$|'
                       r'^[A-Za-z0-9._-]{1,253}(?::[0-9]{1,5})?$')
HASHES = {'sha1', 'sha256', 'sha384', 'sha512'}
PROTOCOLS = {'anyconnect', 'nc', 'pulse', 'gp', 'f5', 'fortinet', 'array',
             'secoclient'}


class ConfigError(ValueError):
    """Raised when an instance cannot be rendered or started safely."""


def run(argv, check=False, capture=True):
    """Run a command without a shell and return CompletedProcess."""
    return subprocess.run(
        argv, check=check,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.PIPE if capture else subprocess.DEVNULL,
        text=True)


def quarantine_duplicate_rc_scripts():
    """Move every executable rc.d copy of this plugin out of the boot path.

    /etc/rc runs every executable script in ``local_startup`` that carries a
    ``# PROVIDE:`` line, and rc.subr only skips the exact suffixes ``.bak``
    and ``.orig``.  Timestamped or numbered backups such as
    ``opnsense-openconnect.bak-20261113130523`` and ``opnsense-openconnect.bak2``
    therefore boot a second, independent set of clients on every reboot.  The
    duplicates fight over the tunnel device, the default route and the NAT
    rules, which is exactly what breaks remote LAN access after a reboot.

    The files are preserved, never deleted: an operator's backups stay
    available in ``rc.d.disabled-openconnect-backups``.
    """
    moved = []
    if not os.path.isdir(RCDIR):
        return moved
    for name in sorted(os.listdir(RCDIR)):
        if not name.startswith('opnsense-openconnect') or name == 'opnsense-openconnect':
            continue
        path = os.path.join(RCDIR, name)
        if not os.path.isfile(path) or os.path.islink(path):
            continue
        if not os.access(path, os.X_OK):
            continue
        try:
            with open(path, 'rb') as handle:
                if b'# PROVIDE:' not in handle.read(4096):
                    continue
        except OSError:
            continue
        os.makedirs(RCDIR_DISABLED, exist_ok=True)
        target = os.path.join(RCDIR_DISABLED, '%s.%d' % (name, int(time.time())))
        try:
            os.rename(path, target)
        except OSError:
            continue
        moved.append(name)
    return moved


def atomic_write(path, content, mode=None):
    """Atomically replace *path* with text content."""
    directory = os.path.dirname(path) or '.'
    fd, temporary = tempfile.mkstemp(prefix='.%s.' % os.path.basename(path),
                                     dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(temporary, mode)
        os.replace(temporary, path)
    except Exception:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise


class ConfigLock:
    """Use the same exclusive lock as OPNsense's Config::lock()."""

    def __init__(self, path=None):
        self.path = path or CONFIG_XML
        self.handle = None

    def __enter__(self):
        self.handle = open(self.path, 'r+b')
        fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
        return self.handle

    def __exit__(self, *exc):
        fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        self.handle.close()
        self.handle = None


class ManagerLock:
    """Serialize all mutating manager actions."""

    def __enter__(self):
        self.handle = open(MANAGER_LOCK, 'w')
        fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        self.handle.close()
        self.handle = None


def text(node, tag):
    child = node.find(tag)
    return (child.text or '').strip() if child is not None else ''


def _safe_value(name, value, required=False, max_length=1024):
    if not isinstance(value, str) or not SAFE_VALUE_RE.fullmatch(value):
        raise ConfigError('%s contains a control character or newline' % name)
    if len(value) > max_length:
        raise ConfigError('%s is longer than %d characters' % (name, max_length))
    if required and not value:
        raise ConfigError('%s is required' % name)
    return value


def validate_instance(inst):
    """Reject unsafe and ambiguous instance configuration."""
    iface = inst['iface']
    if not IFACE_RE.fullmatch(iface):
        raise ConfigError('invalid interface name %r' % iface)
    _safe_value('server', inst['server'], max_length=260)
    if inst['server'] and not SERVER_RE.fullmatch(inst['server']):
        raise ConfigError('invalid VPN server %r' % inst['server'])
    if ':' in inst['server'] and not inst['server'].startswith('['):
        port = inst['server'].rsplit(':', 1)[1]
        if not 1 <= int(port) <= 65535:
            raise ConfigError('invalid VPN server port %r' % port)
    for name in ('user', 'group', 'servercert', 'clientcertificate',
                 'tokenmode', 'tokensecret', 'mode', 'transport'):
        _safe_value(name, inst[name])
    if not isinstance(inst['password'], str) or not PASSWORD_RE.fullmatch(inst['password']):
        raise ConfigError('password contains a NUL or newline')
    if len(inst['password']) > 4096:
        raise ConfigError('password is longer than 4096 characters')
    if inst['hash'] not in HASHES:
        raise ConfigError('invalid certificate hash %r' % inst['hash'])
    if inst['protocol'] not in PROTOCOLS:
        raise ConfigError('invalid protocol %r' % inst['protocol'])
    return inst


def validate_iface(iface):
    if not IFACE_RE.fullmatch(iface):
        raise ConfigError('invalid interface name %r' % iface)
    return iface


def load_instances(path=CONFIG_XML, validate=True):
    """Return validated instance dictionaries from config.xml."""
    if not os.path.exists(path):
        return []
    root = ET.parse(path).getroot()
    container = root.find('OPNsense/openconnect/instances')
    if container is None:
        return []
    result = []
    seen = set()
    for idx, node in enumerate(container.findall('instance')):
        iface = text(node, 'interface') or 'ocvpn%d' % (idx + 1)
        inst = {
            'uuid': node.get('uuid') or ('%02d' % idx),
            'enabled': text(node, 'enabled') == '1',
            'name': text(node, 'name') or iface,
            'server': text(node, 'server'),
            'user': text(node, 'user'),
            'password': text(node, 'password'),
            'servercert': text(node, 'servercert'),
            'hash': text(node, 'hash') or 'sha256',
            'group': text(node, 'group'),
            'clientcertificate': text(node, 'clientcertificate'),
            'tokenmode': text(node, 'tokenmode'),
            'tokensecret': text(node, 'tokensecret'),
            'allowinsecure': text(node, 'allowinsecure') == '1',
            'mode': text(node, 'mode'),
            'transport': text(node, 'transport'),
            'protocol': text(node, 'protocol') or 'anyconnect',
            'gateway_interface': text(node, 'gateway_interface') == '1',
            'iface': iface,
        }
        validate_iface(iface)
        if validate:
            validate_instance(inst)
        if validate and iface in seen:
            raise ConfigError('duplicate interface name %r' % iface)
        seen.add(iface)
        result.append(inst)
    return result


def is_unispoke(inst):
    return inst['protocol'] == 'secoclient'


def render_conf(inst):
    lines = ['user=%s' % inst['user']] if inst['user'] else []
    lines += ['no-dtls', 'non-inter', 'passwd-on-stdin']
    if inst['servercert']:
        lines.append('servercert=%s:%s' % (inst['hash'], inst['servercert']))
    lines.append('authgroup=%s' % (inst['group'] or 'all'))
    if inst['clientcertificate']:
        lines.append('certificate=%s/%s_cert.pem' % (CONFDIR, inst['iface']))
        lines.append('sslkey=%s/%s_key.pem' % (CONFDIR, inst['iface']))
    if inst['tokenmode'] and inst['tokensecret']:
        lines.append('token-mode=%s' % inst['tokenmode'])
        lines.append('token-secret=%s' % inst['tokensecret'])
    if inst['allowinsecure']:
        lines.append('allow-insecure-crypto')
    lines.append('protocol=%s' % inst['protocol'])
    if inst['protocol'] == 'anyconnect':
        lines.append('useragent=AnyConnect')
    return '\n'.join(lines) + '\n'


def render_unispoke_conf(inst):
    lines = ['user=%s' % inst['user']] if inst['user'] else []
    if inst['mode']:
        lines.append('mode=%s' % inst['mode'])
    if inst['transport']:
        lines.append('transport=%s' % inst['transport'])
    if inst['allowinsecure']:
        lines.append('insecure=1')
    return '\n'.join(lines) + '\n'


def rendered_conf(inst):
    return render_unispoke_conf(inst) if is_unispoke(inst) else render_conf(inst)


def write_instance_files(inst):
    os.makedirs(CONFDIR, exist_ok=True)
    paths = [os.path.join(CONFDIR, '%s.%s' % (inst['iface'], suffix))
             for suffix in ('conf', 'secret', 'server')]
    atomic_write(paths[0], rendered_conf(inst), 0o600)
    atomic_write(paths[1], inst['password'] + '\n', 0o600)
    atomic_write(paths[2], inst['server'] + '\n', 0o600)
    return tuple(paths)


def state_path(inst, role):
    return os.path.join(RUNDIR, 'openconnect.%s.%s.pid' % (inst['iface'], role))


def stop_path(inst):
    return os.path.join(RUNDIR, 'openconnect.%s.stop' % inst['iface'])


def logfile(inst):
    return os.path.join(RUNDIR, 'openconnect.%s.log' % inst['iface'])


def legacy_pidfile(inst):
    return os.path.join(RUNDIR, 'openconnect.%s.pid' % inst['iface'])


def parse_process_table(output):
    """Parse ``ps -axo pid=,ppid=,pgid=,sid=,command=`` output."""
    rows = []
    for line in output.splitlines():
        parts = line.strip().split(None, 4)
        if len(parts) != 5:
            continue
        try:
            rows.append({'pid': int(parts[0]), 'ppid': int(parts[1]),
                         'pgid': int(parts[2]), 'sid': int(parts[3]),
                         'command': parts[4]})
        except ValueError:
            continue
    return rows


def process_command():
    """Return a ps argv whose command field is usable on this FreeBSD build."""
    probe = run(['/bin/ps', '-axo', 'pid=,ppid=,pgid=,sid=,command=-ww'])
    if parse_process_table(probe.stdout):
        return ['/bin/ps', '-axo', 'pid=,ppid=,pgid=,sid=,command=-ww']
    # Some OPNsense builds ignore the attached -ww and print only PIDs for
    # keyword fields. The default wide format is portable across those builds.
    return ['/bin/ps', '-axo', 'pid,ppid,pgid,sid,command', '-ww']


def process_table():
    result = run(process_command())
    return parse_process_table(result.stdout)


def _tokens(command):
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _has_exact_argument(tokens, value):
    return any(token == value or token.endswith('=' + value) for token in tokens)


def classify_process(row, inst):
    """Return supervisor, runner and/or client for one process row."""
    command = row['command']
    tokens = _tokens(command)
    roles = set()
    iface = inst['iface']
    runner = UNISPOKE_RUNNER if is_unispoke(inst) else RUNNER
    client = UNISPOKE_BIN if is_unispoke(inst) else BIN

    if re.match(r'^daemon: openconnect-%s\[\d+\] \(daemon\)$' %
                re.escape(iface), command):
        roles.add('supervisor')
    if _has_exact_argument(tokens, runner) and _has_exact_argument(tokens, iface):
        roles.add('runner')
    if any(token == client for token in tokens):
        # Runtime paths are POSIX even when the pure-logic tests run on
        # Windows, where os.path.join() would produce a backslash.
        conf = '%s/%s.conf' % (CONFDIR, iface)
        if is_unispoke(inst):
            if any(tokens[index] == '-vpn-name' and
                   index + 1 < len(tokens) and tokens[index + 1] == iface
                   for index in range(len(tokens))):
                roles.add('client')
        elif _has_exact_argument(tokens, conf):
            roles.add('client')
    return roles


def instance_processes(inst, rows=None):
    """Return role -> PID sets, including legacy daemon parents."""
    rows = process_table() if rows is None else rows
    roles = {'supervisor': set(), 'runner': set(), 'client': set()}
    by_pid = {row['pid']: row for row in rows}
    for row in rows:
        for role in classify_process(row, inst):
            roles[role].add(row['pid'])

    # Older daemon(8) invocations had no unique title. Associate such a
    # wrapper only when it is the direct parent of this instance's runner or
    # client; never match a daemon merely because it contains a common path.
    for pid in set(roles['runner'] | roles['client']):
        parent = by_pid.get(by_pid[pid]['ppid'])
        if parent and parent['command'].startswith('daemon:'):
            roles['supervisor'].add(parent['pid'])
    return roles


def descendants(roots, rows):
    children = {}
    for row in rows:
        children.setdefault(row['ppid'], set()).add(row['pid'])
    found = set(roots)
    pending = list(roots)
    while pending:
        pid = pending.pop()
        for child in children.get(pid, ()):
            if child not in found:
                found.add(child)
                pending.append(child)
    return found


def process_snapshot(inst):
    rows = process_table()
    roles = instance_processes(inst, rows)
    roots = set().union(*roles.values())
    return roles, descendants(roots, rows)


def instance_clean(inst, rows=None):
    """True for exactly one complete process chain and no duplicates."""
    roles = instance_processes(inst, rows)
    expected = {'supervisor': 1, 'client': 1}
    if not is_unispoke(inst):
        expected['runner'] = 1
    return all(len(roles[role]) == count for role, count in expected.items())


def routed_nets(iface):
    result = run(['/usr/bin/netstat', '-rn', '-f', 'inet'])
    nets = set()
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[-1] == iface and '/' in parts[0]:
            try:
                nets.add(str(ipaddress.ip_network(parts[0], strict=False)))
            except ValueError:
                continue
    return nets


def interface_healthy(inst):
    result = run(['/sbin/ifconfig', inst['iface']])
    if result.returncode or 'inet ' not in result.stdout:
        return False
    return bool(routed_nets(inst['iface']))


def instance_healthy(inst, rows=None):
    return instance_clean(inst, rows) and interface_healthy(inst)


def wait_for_routes(targets, timeout=25):
    deadline = time.time() + timeout
    pending = set(targets)
    while pending and time.time() < deadline:
        pending = {iface for iface in pending if not routed_nets(iface)}
        if pending:
            time.sleep(2)
    return pending


def lan_net(root):
    """Return the preferred local IPv4 source network for Source NAT."""
    candidates = []
    interfaces = root.find('interfaces')
    if interfaces is None:
        return None
    for node in interfaces:
        address = text(node, 'ipaddr')
        prefix = text(node, 'subnet')
        kind = text(node, 'type')
        if not address or not prefix.isdigit() or kind in ('none', 'group'):
            continue
        try:
            network = str(ipaddress.ip_network('%s/%s' % (address, prefix),
                                               strict=False))
        except ValueError:
            continue
        candidates.append((node.tag, network))
    for name, network in candidates:
        if name == 'lan':
            return network
    return candidates[0][1] if candidates else None


def nat_desc(iface):
    return 'LAN to remote via OpenConnect tunnel %s MASQ' % iface


def egress_nat_uuid(iface):
    return 'ocvpn-egress-%s' % iface


def egress_nat_desc(iface):
    return 'LAN to internet via OpenConnect tunnel %s MASQ' % iface


def owned_nat_rule(rule, iface=None):
    """A rule is plugin-owned only by its UUID or exact description."""
    uuid = rule.get('uuid') or ''
    description = text(rule, 'description')
    if iface is not None:
        return (uuid in ('ocvpn-%s' % iface, egress_nat_uuid(iface)) or
                description in (nat_desc(iface), egress_nat_desc(iface)))
    match = re.fullmatch(r'LAN to remote via OpenConnect tunnel '
                         r'([A-Za-z][A-Za-z0-9_]{0,14}) MASQ', description)
    egress = re.fullmatch(r'LAN to internet via OpenConnect tunnel '
                          r'([A-Za-z][A-Za-z0-9_]{0,14}) MASQ', description)
    return (bool(re.fullmatch(r'ocvpn-(egress-)?[A-Za-z][A-Za-z0-9_]{0,14}',
                              uuid)) or bool(match) or bool(egress))


def policy_gateway_enabled(root, iface):
    """True when the operator exposed this tunnel to OPNsense policy routing.

    The flag lives on the plugin's own instance record, never on the generated
    interface node: plugins_interfaces() rewrites every property declared by
    openconnect_interfaces() on each write_config(), so an interface-node flag
    latches to whatever it was when the config was last saved.
    """
    container = root.find('OPNsense/openconnect/instances')
    if container is None:
        return False
    for idx, node in enumerate(container.findall('instance')):
        # Match openconnect_instances() in the PHP runtime: an empty GUI
        # interface field is auto-assigned from the instance order.
        value = text(node, 'interface') or 'ocvpn%d' % (idx + 1)
        if value == iface:
            return text(node, 'gateway_interface') == '1'
    return False


def reconcile_nat(root, instances, routes, source_network):
    """Reconcile only plugin-owned Source NAT rules in an XML root.

    Two kinds of rules are owned by this plugin, both keyed by an exact UUID
    or description so user-created rules are never touched:

    * the pushed-route rule, whose destinations follow the routes the server
      actually installed on the tunnel;
    * the egress rule, created only when the operator exposed the tunnel to
      OPNsense policy routing. Policy-routed traffic leaves with the LAN
      source address, which the VPN server drops, so it has to be translated
      to the tunnel address. Without it the tunnel is up while every
      policy-routed client stays offline.
    """
    changed = False

    def ensure(parent, tag):
        nonlocal changed
        node = parent.find(tag)
        if node is None:
            node = ET.SubElement(parent, tag)
            changed = True
        return node

    def set_text(node, tag, value):
        nonlocal changed
        child = node.find(tag)
        if child is None:
            child = ET.SubElement(node, tag)
        if (child.text or '') != value:
            child.text = value
            changed = True

    opnsense = ensure(root, 'OPNsense')
    firewall = ensure(opnsense, 'Firewall')
    filt = ensure(firewall, 'Filter')
    snat = ensure(filt, 'snatrules')
    desired = set(routes) if source_network else set()
    egress = {iface for iface in desired
              if policy_gateway_enabled(root, iface)}

    def upsert(uuid, description, interface, destination):
        nonlocal changed
        matches = [rule for rule in snat.findall('rule')
                   if rule.get('uuid') == uuid or text(rule, 'description') == description]
        rule = matches[0] if matches else None
        for duplicate in matches[1:]:
            snat.remove(duplicate)
            changed = True
        if rule is None:
            rule = ET.SubElement(snat, 'rule')
            rule.set('uuid', uuid)
            for tag in ('enabled', 'nonat', 'nosync', 'sequence', 'interface',
                        'ipprotocol', 'protocol', 'source_net', 'source_not',
                        'source_port', 'destination_net', 'destination_not',
                        'destination_port', 'target', 'target_port', 'poolopts',
                        'poolopts_sourcehashkey', 'staticnatport', 'log',
                        'categories', 'tag', 'tagged', 'endpoint-independent',
                        'description', 'audit'):
                ET.SubElement(rule, tag)
            changed = True
        values = {
            'enabled': '1', 'nonat': '0', 'nosync': '0', 'sequence': '1',
            'interface': interface, 'ipprotocol': 'inet', 'protocol': 'any',
            'source_net': source_network, 'source_not': '0',
            'destination_net': destination,
            'destination_not': '0', 'staticnatport': '0', 'log': '0',
            'endpoint-independent': '0', 'description': description,
        }
        for tag, value in values.items():
            set_text(rule, tag, value)
        return rule

    for iface in sorted(desired):
        upsert('ocvpn-%s' % iface, nat_desc(iface), iface,
               ','.join(sorted(routes[iface])))
    for iface in sorted(egress):
        upsert(egress_nat_uuid(iface), egress_nat_desc(iface), iface, 'any')

    for rule in list(snat.findall('rule')):
        if not owned_nat_rule(rule):
            continue
        uuid = rule.get('uuid') or ''
        interface = text(rule, 'interface')
        if uuid.startswith('ocvpn-egress-'):
            if interface not in egress:
                snat.remove(rule)
                changed = True
        elif interface not in desired:
            snat.remove(rule)
            changed = True
    return changed


def sync_nat(instances):
    """Update plugin-owned Source NAT rules under the OPNsense config lock."""
    if not os.path.exists(CONFIG_XML):
        return False
    with ConfigLock() as config_handle:
        original = config_handle.read()
        root = parse_config_bytes(original)
        routes = {}
        for inst in instances:
            if inst['enabled'] and inst['server'] and inst['user']:
                nets = routed_nets(inst['iface'])
                if nets:
                    routes[inst['iface']] = nets
        changed = reconcile_nat(root, instances, routes, lan_net(root))
        if not changed:
            return False
        # OPNsense keeps an open handle to config.xml and locks that inode.
        # Replacing the inode would let a waiting Config::save() acquire the
        # old handle and overwrite this change with stale data, so write in
        # place while holding the same advisory lock.
        payload = io.BytesIO()
        ET.ElementTree(root).write(payload, encoding='utf-8',
                                   xml_declaration=True)
        data = payload.getvalue()
        try:
            config_handle.seek(0)
            config_handle.truncate()
            config_handle.write(data)
            config_handle.flush()
            os.fsync(config_handle.fileno())
        except Exception:
            # Restore the exact bytes if serialization or writing fails. The
            # lock is still held, so no concurrent OPNsense writer can race.
            config_handle.seek(0)
            config_handle.truncate()
            config_handle.write(original)
            config_handle.flush()
            os.fsync(config_handle.fileno())
            raise
    return True


def parse_config_bytes(original):
    """Parse a complete config snapshot before any destructive write."""
    if not original or not original.strip():
        raise RuntimeError('configuration file is empty; refusing to write it')
    return ET.fromstring(original)


def wan_default():
    result = run(['/usr/bin/netstat', '-rn', '-f', 'inet'])
    for line in result.stdout.splitlines():
        parts = line.split()
        if (len(parts) >= 4 and parts[0] == 'default'
                and not parts[-1].startswith('tun')):
            return parts[1], parts[-1]
    return '', ''


def ensure_tun(inst):
    # openconnect allocates and owns its kernel tunN. Never destroy a numeric
    # tun device by guessed name: it may belong to another configured or
    # unrelated client. Only the explicitly configured interface is ours.
    destroy_interface(inst['iface'])


def interface_is_empty(iface):
    result = run(['/sbin/ifconfig', iface])
    return (result.returncode == 0 and 'inet ' not in result.stdout and
            'inet6 ' not in result.stdout)


def destroy_interface(iface):
    """Destroy a tunnel without allowing a leaked fd to block the manager."""
    result = run(['/usr/bin/timeout', '5', '/sbin/ifconfig', iface, 'destroy'])
    if result.returncode == 124:
        raise RuntimeError('interface %s is still owned by another process' % iface)


def cleanup_legacy():
    """Remove only the retired single-instance implementation."""
    rows = process_table()
    roots = set()
    for row in rows:
        tokens = _tokens(row['command'])
        if any(token.endswith('/Openconnect/run.sh') for token in tokens):
            roots.add(row['pid'])
        if any(token == BIN for token in tokens) and any(
                token.endswith('/openconnect.conf') for token in tokens):
            roots.add(row['pid'])
    by_pid = {row['pid']: row for row in rows}
    for pid in list(roots):
        parent = by_pid.get(by_pid[pid]['ppid'])
        if (parent and parent['command'].startswith('daemon:') and
                '/Openconnect/run.sh' in parent['command']):
            roots.add(parent['pid'])
    terminate(roots, rows, timeout=5)
    for iface in ('ocvpn0', 'tun30000'):
        # Never remove a configured tunnel or one that still carries an
        # address. Only the retired dummy shell is safe to reconcile away.
        if interface_is_empty(iface):
            destroy_interface(iface)
    for path in ('/var/run/openconnect.log', '/usr/local/etc/openconnect.conf',
                 '/dev/ocvpn0'):
        try:
            os.remove(path)
        except OSError:
            pass


def _childless_supervisors(rows):
    parents = {row['ppid'] for row in rows}
    stale = set()
    for row in rows:
        command = row['command']
        if not command.startswith('daemon:'):
            continue
        if ('/Openconnect/run-instance.sh' not in command and
                '/Openconnect/run-unispoke.sh' not in command):
            continue
        if row['pid'] not in parents:
            stale.add(row['pid'])
    return stale


def cleanup_stale_supervisors():
    """Remove a plugin daemon wrapper that no longer owns a runner.

    Pre-1.2.5 daemon titles did not contain the interface name. Such a wrapper
    can survive after its runner and client were stopped and would otherwise
    be invisible to exact per-instance reconciliation.

    A supervised daemon(8) is briefly childless while it respawns its child,
    so one snapshot is not proof of an orphan: the wrapper must stay childless
    across a second snapshot before it is terminated.
    """
    stale = _childless_supervisors(process_table())
    if not stale:
        return
    time.sleep(2)
    rows = process_table()
    still_stale = _childless_supervisors(rows) & stale
    if still_stale:
        terminate(still_stale, rows, timeout=3)


def _pid_alive(pid):
    # Zombie/reparented clients can make kill(pid, 0) succeed even though the
    # process no longer appears in ps. Ask the process table instead.
    result = run(['/bin/ps', '-p', str(pid), '-o', 'pid,stat', '-ww'])
    rows = [line.split() for line in result.stdout.splitlines()[1:]]
    if not any(row and row[0] == str(pid) for row in rows):
        return False
    return not any(len(row) > 1 and row[1].startswith('Z') for row in rows)


def _signal(pid, signal_name):
    if pid <= 1 or pid == os.getpid():
        return
    try:
        os.kill(pid, getattr(signal, 'SIG' + signal_name))
    except ProcessLookupError:
        return
    except (OSError, AttributeError) as error:
        # Never fail silently: a missing signal name would turn stop into a
        # no-op while processes keep the tunnel and routes alive.
        raise RuntimeError('cannot signal pid %d with %s: %s' %
                           (pid, signal_name, error))


def terminate(pids, rows, timeout=10):
    """Terminate exact PIDs and their descendants; never use pkill."""
    targets = descendants(set(pids), rows)
    supervisors = {row['pid'] for row in rows
                   if row['command'].startswith('daemon:')}
    supervisor_targets = targets & supervisors
    child_targets = targets - supervisor_targets

    def signal_until_gone(pids, signal_name, wait):
        for pid in pids:
            _signal(pid, signal_name)
        deadline = time.time() + wait
        while time.time() < deadline:
            if not any(_pid_alive(pid) for pid in pids):
                return
            time.sleep(0.25)

    # daemon(8) may restart its child while handling TERM. Kill the supervisor
    # first so no replacement runner/client can appear, then stop the exact
    # child set captured from the same process-table snapshot.
    signal_until_gone(sorted(supervisor_targets), 'KILL', 3)
    signal_until_gone(sorted(child_targets), 'TERM', timeout)
    signal_until_gone(sorted(child_targets), 'KILL', 3)


def stop_instance(inst):
    """Stop every process belonging to exactly this instance."""
    atomic_write(stop_path(inst), '1\n', 0o600)
    # A process can exec or spawn while another one is being stopped. Keep
    # reconciling fresh snapshots until the instance owns no process at all.
    for _attempt in range(6):
        roles, _targets = process_snapshot(inst)
        roots = set().union(*roles.values())
        if not roots:
            break
        terminate(roots, process_table(), timeout=3)
        time.sleep(0.25)
    else:
        raise RuntimeError('could not stop all processes for %s' % inst['iface'])

    for role in ('supervisor', 'runner', 'client'):
        try:
            os.remove(state_path(inst, role))
        except OSError:
            pass
    for path in (legacy_pidfile(inst), stop_path(inst)):
        try:
            os.remove(path)
        except OSError:
            pass

    # Destroying a tun device blocks while any client still owns its fd. Never
    # destroy before the exact process set has disappeared.
    if not any(instance_processes(inst).values()):
        destroy_interface(inst['iface'])
    _restore_wan(inst)
    sync_service_pidfile(load_instances(validate=False))


def _restore_wan(inst):
    path = os.path.join(RUNDIR, 'openconnect_%s.wan_gw' % inst['iface'])
    try:
        with open(path) as handle:
            saved = handle.read().splitlines()
    except OSError:
        return
    gateway = saved[0] if saved else ''
    interface = saved[1] if len(saved) > 1 else ''
    current_gw, current_if = wan_default()
    if not gateway or (current_gw == gateway and
                       (not interface or current_if == interface)):
        return
    run(['/sbin/route', 'delete', 'default'])
    command = ['/sbin/route', 'add', 'default', gateway]
    if interface:
        command += ['-ifp', interface]
    run(command)


def start_instance(inst):
    write_instance_files(inst)
    ensure_tun(inst)
    gateway, interface = wan_default()
    atomic_write(os.path.join(RUNDIR, 'openconnect_%s.wan_gw' % inst['iface']),
                 '%s\n%s\n' % (gateway, interface), 0o600)
    try:
        os.remove(logfile(inst))
    except OSError:
        pass
    for role in ('supervisor', 'runner', 'client'):
        try:
            os.remove(state_path(inst, role))
        except OSError:
            pass
    try:
        os.remove(stop_path(inst))
    except OSError:
        pass
    runner = UNISPOKE_RUNNER if is_unispoke(inst) else RUNNER
    # -f closes inherited stdio. Without it daemon's descendant keeps the
    # manager's capture pipe open and subprocess.run() never returns.
    command = [DAEMON, '-f', '-r', '-R', '30',
               '-P', state_path(inst, 'supervisor'),
               '-p', state_path(inst, 'runner'),
               '-o', logfile(inst),
               '-t', 'openconnect-%s' % inst['iface'],
               runner, inst['iface']]
    result = run(command)
    if result.returncode:
        raise RuntimeError('daemon failed for %s: %s' %
                           (inst['iface'], result.stderr.strip()))


def sync_service_pidfile(instances):
    """Write live client PIDs for OPNsense's Services widget."""
    pids = []
    for inst in instances:
        pids.extend(sorted(instance_processes(inst)['client']))
    if pids:
        atomic_write(SERVICE_PIDFILE, ''.join('%d\n' % pid for pid in pids), 0o644)
    else:
        try:
            os.remove(SERVICE_PIDFILE)
        except OSError:
            pass


def _ghost_instance(iface):
    return {'iface': iface, 'uuid': '', 'server': '',
            'protocol': 'anyconnect'}


def reconcile_instances(instances):
    """Converge every configured and stale instance to one healthy session."""
    started = 0
    active = {inst['iface'] for inst in instances}
    for inst in instances:
        configured = inst['enabled'] and inst['server'] and inst['user']
        if not configured:
            stop_instance(inst)
            continue
        conf_path = os.path.join(CONFDIR, '%s.conf' % inst['iface'])
        try:
            with open(conf_path) as handle:
                old_conf = handle.read()
        except OSError:
            old_conf = None
        if old_conf == rendered_conf(inst) and instance_healthy(inst):
            continue
        stop_instance(inst)
        start_instance(inst)
        started += 1

    # Config files are the durable record of instances removed from the GUI.
    for conf in glob.glob(os.path.join(CONFDIR, '*.conf')):
        iface = os.path.splitext(os.path.basename(conf))[0]
        if iface not in active and IFACE_RE.fullmatch(iface):
            stop_instance(_ghost_instance(iface))
    return started


def status_instances(instances):
    for inst in instances:
        roles = instance_processes(inst)
        clients = sorted(roles['client'])
        if instance_healthy(inst):
            state = 'running as pid %d' % clients[0]
        elif clients:
            state = 'degraded (client pid %s; duplicate or no tunnel route)' % (
                ','.join(str(pid) for pid in clients))
        else:
            state = 'not running'
        print('%-10s %-28s %s' % (inst['iface'], inst['server'], state))
    if not instances:
        print('openconnect: no instances configured')


def reload_filter():
    """Re-register dynamic interfaces and reload the filter rules."""
    run(['/usr/local/sbin/pluginctl', '-i'])
    run(['/usr/local/etc/rc.filter_configure', 'skip_alias'])


def _run_action(action):
    # Stop must remain available even when a bad GUI edit prevents a start.
    instances = load_instances(validate=action not in ('stop', 'nat'))
    if action != 'status':
        # Every mutating action, including the background NAT refresh, must
        # first clear duplicate boot scripts: one of them starting a client
        # would otherwise race the reconciliation that follows.
        for name in quarantine_duplicate_rc_scripts():
            print('quarantined duplicate rc.d script: %s' % name)
    if action == 'nat':
        # Refresh plugin-owned Source NAT only. The supervised runner calls
        # this after it reconnects on its own, so routes that changed between
        # attempts cannot leave the tunnel unreachable until the next
        # manager action. A background refresh must never fail on a bad GUI
        # edit, hence the unvalidated instance list (interface names are
        # still checked by validate_iface()).
        if sync_nat(instances):
            reload_filter()
        return 0
    if action != 'status':
        cleanup_legacy()
        cleanup_stale_supervisors()
    if action == 'stop':
        for inst in instances:
            stop_instance(inst)
    elif action in ('start', 'restart', 'sync'):
        started = reconcile_instances(instances)
        pending = wait_for_routes([inst['iface'] for inst in instances
                                   if inst['enabled'] and inst['server']
                                   and inst['user']])
        sync_service_pidfile(instances)
        verb = 'synced' if action == 'sync' else 'started'
        print('%d instance(s) %s' % (started, verb))
        if pending:
            print('route pending: %s' % ', '.join(sorted(pending)))
    else:
        status_instances(instances)
        sync_service_pidfile(instances)
        return 0

    sync_nat(instances)
    # reload_filter() re-registers dynamic interfaces before rebuilding the
    # filter, so a policy-gateway toggle takes effect even when no tunnel
    # process had to be restarted.
    reload_filter()
    return 0


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in (
            'start', 'stop', 'restart', 'status', 'sync', 'nat'):
        print('usage: run_instances.py (start|stop|restart|sync|status|nat)')
        return 1
    action = sys.argv[1]
    try:
        # status refreshes the aggregate service pidfile, so it must not race
        # a start/stop reconciliation that is changing the same process set.
        with ManagerLock():
            return _run_action(action)
    except (ConfigError, ET.ParseError, RuntimeError) as error:
        print('openconnect: %s' % error, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
