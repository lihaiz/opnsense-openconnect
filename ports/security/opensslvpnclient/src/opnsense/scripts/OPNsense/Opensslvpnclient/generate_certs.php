#!/usr/local/bin/php
<?php

require_once('config.inc');
require_once('certs.inc');
require_once('legacy_bindings.inc');

use OPNsense\Core\Config;

$configObj = Config::getInstance()->object();
$cert_pem_content = '';
$key_pem_content = '';

if (isset($configObj->OPNsense->opensslvpnclient->instances)) {
    foreach ($configObj->OPNsense->opensslvpnclient->instances->children() as $instance) {
        $cert_refid = (string)$instance->clientcertificate;
        if ($cert_refid == '') {
            continue;
        }
        foreach ($configObj->cert as $cert) {
            if ($cert_refid != (string)$cert->refid) {
                continue;
            }
            $cert_pem_content .= trim(str_replace("\n\n", "\n", str_replace(
                "\r", '', base64_decode((string)$cert->crt)
            ))) . "\n";
            $key_pem_content .= trim(str_replace("\n\n", "\n", str_replace(
                "\r", '', base64_decode((string)$cert->prv)
            ))) . "\n";
        }
    }
}

$directory = '/usr/local/etc/opensslvpnclient';
if (!is_dir($directory)) {
    mkdir($directory, 0700, true);
}
$cert_file = $directory . '/client_cert.pem';
$key_file = $directory . '/client_key.pem';

if (!file_put_contents($cert_file, $cert_pem_content)) {
    fwrite(STDERR, "Unable to write {$cert_file}\n");
    exit(1);
}
chmod($cert_file, 0600);

if (!file_put_contents($key_file, $key_pem_content)) {
    fwrite(STDERR, "Unable to write {$key_file}\n");
    exit(1);
}
chmod($key_file, 0600);
exit(0);
