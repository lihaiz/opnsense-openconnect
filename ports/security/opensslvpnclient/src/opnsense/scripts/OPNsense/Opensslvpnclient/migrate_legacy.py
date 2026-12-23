#!/usr/local/bin/python3
"""Migrate the former os-openconnect overlay into the independent plugin.

The old release stored instances under ``OPNsense/openconnect``. This tool
copies that subtree to ``OPNsense/opensslvpnclient`` exactly once while
holding the same advisory config.xml lock used by OPNsense. It never removes
the old subtree, making rollback possible.

Usage: migrate_legacy.py [--check]
"""

import copy
import fcntl
import os
import shutil
import sys
import time
import uuid
import xml.etree.ElementTree as ET


CONFIG = '/conf/config.xml'
SOURCE = 'OPNsense/openconnect'
TARGET_PARENT = 'OPNsense'
TARGET = 'opensslvpnclient'
LEGACY_VERSION = '2.0.0'


def migrate(root):
    opnsense = root.find(TARGET_PARENT)
    if opnsense is None:
        return False, 'no OPNsense configuration'

    old = root.find(SOURCE)
    new = opnsense.find(TARGET)
    if old is None and new is None:
        return False, 'no legacy or current instance data'

    copied = False
    if (old is not None and
            (new is None or new.find('instances/instance') is None)):
        migrated = copy.deepcopy(old)
        migrated.tag = TARGET
        migrated.set('migrated_from', 'openconnect')
        migrated.set('migrated_at', time.strftime('%Y-%m-%dT%H:%M:%SZ',
                                                   time.gmtime()))
        migrated.set('version', LEGACY_VERSION)
        if new is not None:
            opnsense.remove(new)
        opnsense.append(migrated)
        copied = True
    elif new is not None:
        migrated = new
    else:
        return False, 'no legacy instance data'
    gateways = migrate_gateways(root, migrated)
    if not copied and not gateways:
        return False, 'current opensslvpnclient configuration already exists'
    message = ('copied OPNsense/openconnect to OPNsense/opensslvpnclient'
               if copied else 'current configuration already exists')
    if gateways:
        message += '; added {} compatibility gateway(s)'.format(gateways)
    return True, message


def migrate_gateways(root, migrated):
    """Create missing gateways referenced by pre-v2 policy-routing rules.

    The former overlay exposed tunnel interfaces to the gateway model and
    existing firewall rules can still refer to names such as
    ``OPENCONNECT HOME_GW``. OPNsense ignores those references when the
    matching gateway_item is absent, silently removing route-to from pf.
    Add only missing items and never overwrite operator-created gateways.
    """
    opnsense = root.find('OPNsense')
    firewall = opnsense.find('Firewall') if opnsense is not None else None
    if firewall is None:
        return 0
    references = set()
    for rule in firewall.findall('.//rule'):
        value = (rule.findtext('gateway') or '').strip()
        if value:
            references.add(value)
    if not references:
        return 0

    gateways = opnsense.find('gateways')
    if gateways is None:
        gateways = ET.SubElement(opnsense, 'gateways')
    existing = {(item.findtext('name') or '').strip()
                for item in gateways.findall('gateway_item')}
    interfaces = {}
    instances = migrated.find('instances')
    if instances is not None:
        for idx, instance in enumerate(instances.findall('instance')):
            name = (instance.findtext('name') or '').strip()
            iface = (instance.findtext('interface') or '').strip()
            if not iface:
                iface = 'ocvpn{}'.format(idx + 1)
            if name:
                interfaces['OPENCONNECT {}_GW'.format(name)] = iface

    added = 0
    for name in sorted(references):
        if name in existing or name not in interfaces:
            continue
        item = ET.SubElement(gateways, 'gateway_item')
        item.set('uuid', str(uuid.uuid4()))
        values = (
            ('disabled', '0'),
            ('name', name),
            ('descr', 'OpenSSL VPN Client compatibility gateway'),
            ('interface', interfaces[name]),
            ('ipprotocol', 'inet'),
            ('gateway', ''),
            ('defaultgw', '0'),
            ('fargw', '0'),
            ('monitor_disable', '1'),
            ('monitor_noroute', '0'),
            ('monitor_killstates', '0'),
            ('monitor_killstates_priority', '0'),
            ('force_down', '0'),
            ('nosync', '0'),
            ('priority', '255'),
            ('weight', '1'),
        )
        for tag, value in values:
            ET.SubElement(item, tag).text = value
        existing.add(name)
        added += 1
    return added


def main():
    check_only = len(sys.argv) == 2 and sys.argv[1] == '--check'
    if not os.path.exists(CONFIG):
        print('config.xml is missing')
        return 1
    with open(CONFIG, 'r+b') as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        original = handle.read()
        if not original.strip():
            raise RuntimeError('config.xml is empty; refusing to migrate')
        root = ET.fromstring(original)
        changed, message = migrate(root)
        print(message)
        if changed and not check_only:
            payload = ET.tostring(root, encoding='utf-8', xml_declaration=True)
            stamp = time.strftime('%Y%m%d-%H%M%S')
            backup = '{}.bak-opensslvpnclient-{}'.format(CONFIG, stamp)
            shutil.copy2(CONFIG, backup)
            try:
                handle.seek(0)
                handle.truncate()
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            except Exception:
                handle.seek(0)
                handle.truncate()
                handle.write(original)
                handle.flush()
                os.fsync(handle.fileno())
                raise
            print('configuration backup: {}'.format(backup))
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return 0


if __name__ == '__main__':
    sys.exit(main())
