<?php

namespace OPNsense\Opensslvpnclient\Api;

use OPNsense\Base\ApiMutableServiceControllerBase;

class ServiceController extends ApiMutableServiceControllerBase
{
    protected static $internalServiceClass = '\OPNsense\Opensslvpnclient\General';
    protected static $internalServiceTemplate = 'OPNsense/Opensslvpnclient';
    protected static $internalServiceEnabled = '';
    protected static $internalServiceName = 'opensslvpnclient';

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
