# Third-party notices

This package bundles a prebuilt binary of **UniSpoke** for FreeBSD amd64.

- Project: https://github.com/NixaVulpi/UniSpoke
- License: MIT
- Copyright © 2026 NixaVulpi

UniSpoke is an experimental Leagsoft UniVPN (Huawei SVN) SSL VPN client that
implements both the Legacy and V1 protocols. The vendored FreeBSD amd64 binary
lives at `ports/security/opensslvpnclient/src/sbin/unispoke`, is installed to
`/usr/local/sbin/unispoke`, and is used as the `secoclient` protocol backend by
this plugin. The binary is copied unmodified by the package build.

OpenConnect itself is not bundled. The plugin invokes the separately
installable `security/openconnect` system package and the
`net/vpnc-scripts` package for tunnel setup, so their licenses and notices
remain with those packages.

MIT License text:

The MIT License (MIT)
=====================

Copyright © 2026 NixaVulpi

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN
AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
