<?php

namespace OPNsense\Opensslvpnclient\Api;

use OPNsense\Base\ApiMutableServiceControllerBase;
use OPNsense\Core\Backend;

class ServiceController extends ApiMutableServiceControllerBase
{
    protected static $internalServiceClass = '\OPNsense\Opensslvpnclient\General';
    protected static $internalServiceTemplate = 'OPNsense/Opensslvpnclient';
    protected static $internalServiceName = 'opensslvpnclient';

    /**
     * This plugin is a collection of independently enabled instances, so the
     * base controller's single top-level "enabled" boolean cannot represent
     * it. Treat the service as enabled when at least one instance is enabled.
     */
    protected function serviceEnabled()
    {
        foreach ($this->getModel()->instances->instance->iterateItems() as $instance) {
            if ((string)$instance->enabled === '1') {
                return true;
            }
        }
        return false;
    }

    /**
     * Return a service-widget status compatible with the instance manager.
     *
     * The base implementation looks for the literal "is running", while this
     * multi-instance service reports "running as pid N". Without this override
     * the page's initial service-status request returns HTTP 500 and the GUI
     * displays the generic error dialog before the operator clicks anything.
     */
    public function statusAction()
    {
        $backend = new Backend();
        $response = $backend->configdRun(
            escapeshellarg(static::$internalServiceName) . ' status'
        );
        $enabled = $this->serviceEnabled();
        $running = preg_match('/\brunning as pid [0-9]+\b|\bis running\b/', $response);

        if ($running) {
            $status = 'running';
        } elseif ($enabled) {
            $status = 'stopped';
        } else {
            $status = 'disabled';
        }

        return [
            'status' => $status,
            'widget' => [
                'caption_restart' => gettext('Restart'),
                'caption_start' => gettext('Start'),
                'caption_stop' => gettext('Stop'),
            ],
        ];
    }

    protected function invokeInterfaceRegistration()
    {
        return true;
    }

    public function reconfigureAction()
    {
        $ret = ['status' => 'failed'];
        if ($this->request->isPost()) {
            $backend = new \OPNsense\Core\Backend();
            $result = trim($backend->configdRun('opensslvpnclient sync'));

            if ($this->invokeInterfaceRegistration()) {
                $this->runInterfaceRegistration();
            }
            if ($this->invokeFirewallReload()) {
                $backend->configdRun('filter reload skip_alias');
            }

            $template_result = trim($backend->configdpRun(
                'template reload',
                [static::$internalServiceTemplate]
            ));
            if ($template_result !== 'OK') {
                throw new \OPNsense\Base\UserException(sprintf(
                    gettext('Template generation failed for internal service "%s".'),
                    static::$internalServiceName
                ), gettext('Configuration exception'));
            }
            $ret['status'] = ($result === 'OK') ? 'ok' : 'failed';
            if ($ret['status'] !== 'ok') {
                $ret['status_msg'] = gettext('The tunnel manager did not synchronize.');
            }
        }
        return $ret;
    }
}
