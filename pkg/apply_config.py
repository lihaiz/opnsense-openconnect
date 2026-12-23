#!/usr/local/bin/python3
"""Merge the OpenConnect multi-instance config snippets into /conf/config.xml.

Idempotent. This is the GENERIC installer: it does NOT write any VPN instance,
server, user, password, tunnel interface or remote subnet. Instances are added
and edited in the GUI (Services -> OpenConnect), and the runtime manager
(run_instances.py) derives Source NAT automatically from the routes each VPN
server actually pushes. The LAN source subnet is auto-detected too.
"""
import fcntl
import io
import os
import shutil
import sys
import time
import xml.etree.ElementTree as ET

CONFIG = '/conf/config.xml'
MODEL = '/usr/local/opnsense/mvc/app/models/OPNsense/Openconnect/General.xml'
PLUGIN_VERSION = '1.2.6'

# Extra protocol backends not present in the stock os-openconnect model.
# UniSpoke (Huawei SecoClient/SVN, Legacy + V1) is added as 'secoclient'.
EXTRA_PROTOCOLS = (
    ('secoclient', 'Huawei SecoClient (UniSpoke)'),
)

# LAN subnet is auto-detected by run_instances.py (_lan_net) from the
# <interfaces>/<lan> entry in config.xml. No override is needed here.

def find_or_create(parent, tag):
    node = parent.find(tag)
    if node is None:
        node = ET.SubElement(parent, tag)
    return node


def parse_locked(handle, description):
    original = handle.read()
    if not original or not original.strip():
        raise RuntimeError('%s is empty; refusing to overwrite it' % description)
    return original, ET.fromstring(original)


def write_locked(handle, original, root):
    """Serialize completely before replacing the locked file contents."""
    payload = io.BytesIO()
    ET.ElementTree(root).write(payload, encoding='utf-8',
                               xml_declaration=True)
    data = payload.getvalue()
    try:
        handle.seek(0)
        handle.truncate()
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    except Exception:
        handle.seek(0)
        handle.truncate()
        handle.write(original)
        handle.flush()
        os.fsync(handle.fileno())
        raise

# Extra per-instance OptionFields for the secoclient backend (UniSpoke).
# UniSpoke auto-detects both, so these default to 'auto'; they exist only to
# let an operator force a specific mode/transport when auto-detection misjudges
# a gateway.  The field/option names mirror UniSpoke's CLI flags.
SECOCLIENT_FIELDS = (
    ('mode', 'Gateway mode', (('auto', 'Auto-detect'), ('legacy', 'Legacy'), ('v1', 'V1'))),
    ('transport', 'Data transport', (('auto', 'Auto-detect'), ('udp', 'UDP'), ('tcp', 'TCP/TLS'))),
)

# Per-instance opt-in for policy routing.  Default off: a plain VPN client
# that only consumes the routes the server pushes needs no gateway at all.
# Turning it on exposes the tunnel to the OPNsense gateway model so firewall
# rules can route selected clients into it.
EXTRA_INSTANCE_FIELDS = (
    ('gateway_interface', 'BooleanField'),
)


def _option_field(name, label, choices):
    el = ET.Element(name, type='OptionField')
    req = ET.SubElement(el, 'Required')
    req.text = 'N'
    dflt = ET.SubElement(el, 'Default')
    dflt.text = 'auto'
    ov = ET.SubElement(el, 'OptionValues')
    for value, text in choices:
        o = ET.SubElement(ov, value)
        o.text = text
    return el


def patch_model():
    """Add the secoclient protocol option and its per-instance mode/transport
    OptionFields to the stock model.  Idempotent: only inserts what is missing.
    """
    if not os.path.exists(MODEL):
        return False
    with open(MODEL, 'r+b') as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        original, root = parse_locked(handle, 'OpenConnect model')
        changed = False

    # 1) protocol dropdown: drop the stock Huawei UniVPN (experimental) option
    #    (it only speaks the Huawei V1 dialect and is replaced by UniSpoke), and
    #    add the secoclient backend.
        for opt in root.iter('protocol'):
            ov = opt.find('OptionValues')
            if ov is None:
                continue
            for e in list(ov):
                if (e.tag or '') == 'univpn':
                    ov.remove(e)
                    changed = True
            existing = set((e.tag or '') for e in ov)
            for value, label in EXTRA_PROTOCOLS:
                if value not in existing:
                    el = ET.SubElement(ov, value)
                    el.text = label
                    changed = True

        # 2) instance-level mode/transport OptionFields for UniSpoke
        inst = None
        for e in root.iter('instance'):
            inst = e
            break
        if inst is not None:
            existing = set(e.tag for e in inst)
            for name, label, choices in SECOCLIENT_FIELDS:
                if name not in existing:
                    inst.append(_option_field(name, label, choices))
                    changed = True
            for name, kind in EXTRA_INSTANCE_FIELDS:
                if name not in existing:
                    el = ET.SubElement(inst, name, type=kind)
                    default = ET.SubElement(el, 'Default')
                    default.text = '0'
                    changed = True

        if changed:
            write_locked(handle, original, root)
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return changed


def migrate_gateway_opt_in(root):
    """Move the legacy interface-node opt-in onto the instance record.

    Builds that only had the interface-node checkbox used that node as their
    source of truth.  Copy it once before the first save under the new model.
    Instances without an explicit interface are matched by their
    runtime-derived ocvpnN name.
    """
    container = root.find('OPNsense/openconnect/instances')
    if container is None:
        return False
    interfaces = root.find('interfaces')
    changed = False
    for idx, instance in enumerate(container.findall('instance')):
        iface = (instance.findtext('interface') or '').strip() or 'ocvpn%d' % (idx + 1)
        field = instance.find('gateway_interface')
        legacy = interfaces.find('%s/gateway_interface' % iface) if interfaces is not None else None
        value = (legacy.text or '').strip() if legacy is not None else ''
        if field is None:
            field = ET.SubElement(instance, 'gateway_interface')
            field.text = '1' if value == '1' else '0'
            changed = True
        elif not (field.text or '').strip() and value == '1':
            field.text = '1'
            changed = True
    return changed


def main():
    ts = time.strftime('%Y%m%d-%H%M%S')
    shutil.copy2(CONFIG, CONFIG + '.bak-pkg-' + ts)
    print('backed up config.xml ->', CONFIG + '.bak-pkg-' + ts)

    # Config::lock() uses flock on config.xml itself. Keep the inode and hold
    # the same lock for the complete read/modify/write transaction.
    with open(CONFIG, 'r+b') as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        original, root = parse_locked(handle, 'config.xml')

        # Ensure the plugin config tree exists (empty; GUI manages instances).
        opnsense = find_or_create(root, 'OPNsense')
        oc = find_or_create(opnsense, 'openconnect')
        find_or_create(oc, 'instances')
        oc.set('version', PLUGIN_VERSION)

        # One-way migration from builds that stored this opt-in on the
        # generated interface node. Do not overwrite an explicit new value.
        migrate_gateway_opt_in(root)

        # Runtime Source NAT is managed dynamically by run_instances.py. Do
        # not remove user-owned legacy rules merely because they use ocvpn*.
        write_locked(handle, original, root)
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    print('config.xml prepared. Add instances in the GUI; LAN net is auto-detected.')

    if patch_model():
        print('patched model General.xml with extra protocol backends')
    return 0

if __name__ == '__main__':
    sys.exit(main())
