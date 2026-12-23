<?php

namespace OPNsense\Opensslvpnclient\Api;

use OPNsense\Base\ApiMutableModelControllerBase;

class GeneralController extends ApiMutableModelControllerBase
{
    protected static $internalModelClass = '\OPNsense\Opensslvpnclient\General';
    protected static $internalModelName = 'opensslvpnclient';

    public function searchInstanceAction()
    {
        return $this->searchBase(
            'instances.instance',
            ['enabled', 'name', 'server', 'protocol', 'interface']
        );
    }

    public function addInstanceAction()
    {
        return $this->addBase('instance', 'instances.instance');
    }

    public function getInstanceAction($uuid = null)
    {
        return $this->getBase('instance', 'instances.instance', $uuid);
    }

    public function setInstanceAction($uuid)
    {
        return $this->setBase('instance', 'instances.instance', $uuid);
    }

    public function delInstanceAction($uuid)
    {
        return $this->delBase('instances.instance', $uuid);
    }

    public function toggleInstanceAction($uuid, $enabled = null)
    {
        return $this->toggleBase('instances.instance', $uuid, $enabled);
    }

    public function statusAction()
    {
        $backend = new \OPNsense\Core\Backend();
        $raw = $backend->configdRun('opensslvpnclient status');
        $rows = [];
        foreach (preg_split('/\r?\n/', trim((string)$raw)) as $line) {
            if (preg_match('/^(\S+)\s+(\S+)\s+(running as pid \d+|not running|degraded.*)$/', $line, $m)) {
                $rows[] = [
                    'interface' => $m[1],
                    'server' => $m[2],
                    'state' => $m[3],
                    'running' => strpos($m[3], 'running as pid') === 0,
                ];
            }
        }
        return ['rows' => $rows];
    }

    public function logAction($iface)
    {
        $iface = preg_replace('/[^A-Za-z0-9_-]/', '', (string)$iface);
        if ($iface === '') {
            return ['lines' => [], 'iface' => ''];
        }
        $file = '/var/run/opensslvpnclient.' . $iface . '.log';
        $lines = [];
        if (is_readable($file)) {
            $out = [];
            exec('tail -n 100 ' . escapeshellarg($file) . ' 2>&1', $out);
            $lines = $out;
        }
        return ['iface' => $iface, 'lines' => $lines];
    }
}
