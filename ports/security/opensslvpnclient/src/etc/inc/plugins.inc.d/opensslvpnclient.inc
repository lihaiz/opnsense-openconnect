<?php

/*
 * OpenSSL VPN Client instance hooks.
 *
 * Every symbol and configuration lookup in this file uses the plugin's own
 * opensslvpnclient namespace. It deliberately does not define the stock
 * openconnect_* hooks owned by os-openconnect.
 */

function opensslvpnclient_gateway_interface($instance)
{
    return !empty($instance->gateway_interface);
}

function opensslvpnclient_instances()
{
    $result = array();
    $configObj = \OPNsense\Core\Config::getInstance()->object();
    if (!isset($configObj->OPNsense->opensslvpnclient->instances)) {
        return $result;
    }
    $instances = $configObj->OPNsense->opensslvpnclient->instances;
    $idx = 0;
    foreach ($instances->children() as $instance) {
        $enabled = ((string)$instance->enabled == '1');
        $iface = trim((string)$instance->interface);
        if ($iface == '') {
            $iface = 'ocvpn' . ($idx + 1);
        }
        $result[] = array(
            'enabled' => $enabled,
            'iface' => $iface,
            'name' => trim((string)$instance->name) ?: $iface,
            'gateway_interface' => opensslvpnclient_gateway_interface($instance),
        );
        $idx++;
    }
    return $result;
}

function opensslvpnclient_enabled()
{
    foreach (opensslvpnclient_instances() as $inst) {
        if ($inst['enabled']) {
            return true;
        }
    }
    return false;
}

function opensslvpnclient_services()
{
    $services = array();
    if (opensslvpnclient_enabled()) {
        $services[] = array(
            'description' => gettext('OpenSSL VPN Client'),
            'configd' => array(
                'restart' => array('opensslvpnclient restart'),
                'start' => array('opensslvpnclient start'),
                'stop' => array('opensslvpnclient stop'),
            ),
            'name' => 'opensslvpnclient',
            'pidfile' => '/var/run/opensslvpnclient.pid'
        );
    }
    return $services;
}

function opensslvpnclient_interfaces()
{
    $interfaces = array();
    foreach (opensslvpnclient_instances() as $inst) {
        if (!$inst['enabled']) {
            continue;
        }
        $if = $inst['iface'];
        $oic = array('enable' => true);
        $oic['if'] = $if;
        $oic['descr'] = 'OpenConnect ' . $inst['name'];
        $oic['type'] = 'group';
        $policy_gateway = !empty($inst['gateway_interface']);
        $oic['virtual'] = $policy_gateway ? 0 : true;
        $oic['gateway_interface'] = $policy_gateway ? '1' : '0';
        $oic['networks'] = array();
        $interfaces[$if] = $oic;
    }
    return $interfaces;
}

function opensslvpnclient_xmlrpc_sync()
{
    return array(array(
        'id' => 'opensslvpnclient',
        'section' => 'OPNsense.opensslvpnclient',
        'description' => gettext('OpenSSL VPN Client'),
        'services' => array('opensslvpnclient'),
    ));
}

function opensslvpnclient_devices()
{
    $devices = array();
    foreach (opensslvpnclient_instances() as $inst) {
        $devices[] = array(
            'pattern' => '^' . preg_quote($inst['iface'], '/') . '$',
            'volatile' => true,
        );
    }
    return $devices;
}
