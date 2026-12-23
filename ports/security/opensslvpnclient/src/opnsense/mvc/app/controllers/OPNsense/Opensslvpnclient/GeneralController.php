<?php

namespace OPNsense\Opensslvpnclient;

use OPNsense\Base\ControllerBase;

class GeneralController extends ControllerBase
{
    public function indexAction()
    {
        $this->view->formDialogInstance = $this->getForm('dialogInstance');
        $this->view->formGridInstance = $this->getFormGrid('dialogInstance', 'instances');
        $this->view->pick('OPNsense/Opensslvpnclient/general');
    }
}
