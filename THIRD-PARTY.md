# Third-party software

No third-party source code is stored here, except for the few lines of Radicale that surround our changes in [backend-only.patch](imports/radicale/backend-only.patch) and of DAVx5 in [synctools.patch](imports/davx5/synctools.patch) and [engine.patch](imports/davx5/engine.patch). The setup downloads everything else.

| Software | Version | License | Used for |
| --- | --- | --- | --- |
| [Radicale](https://github.com/Kozea/Radicale) | 3.9.4 | GPL-3.0-or-later | Storage engine |
| [vobject](https://github.com/py-vobject/vobject) | 0.9.12 | Apache-2.0 | Engine: reads calendar and contact files |
| [python-dateutil](https://github.com/dateutil/dateutil) | 4.0.0 | BSD-3-Clause | Engine: repeating events |
| [defusedxml](https://github.com/tiran/defusedxml) | 0.7.1 | PSF-2.0 | Engine and DAV: safe XML |
| [passlib](https://pypi.org/project/passlib/) | 1.9.6 | BSD-3-Clause | Engine: password hashes |
| [pytz](https://pypi.org/project/pytz/) | 2026.6 | MIT | Engine: time zones |
| [six](https://github.com/benjaminp/six) | 1.17.0 | MIT | Engine |
| [tzdata](https://pypi.org/project/tzdata/) | 2026.6 | Apache-2.0 | Engine: time zone data |
| [cryptography](https://github.com/pyca/cryptography) | 51.0.1 | Apache-2.0 or BSD-3-Clause | Encrypted history |
| [PyJWT](https://github.com/jpadilla/pyjwt) | 2.15.1 | MIT | Reads and signs tokens for the sign-in |
| [Inter](https://github.com/rsms/inter), as packed by Fontsource 6.0.0, [stored here](services/dav_policy/page/LICENSE-inter.txt) | 4 | OFL-1.1 | The letters of DAV Admin |
| [Waitress](https://github.com/Pylons/waitress) | 3.0.2 | ZPL-2.1 | Web server |
| [cffi](https://pypi.org/project/cffi/) | 2.1.1 | MIT-0 | Needed by cryptography |
| [pycparser](https://github.com/eliben/pycparser) | 3.12 | BSD-3-Clause | Needed by cffi |

The browser test uses [Playwright](https://github.com/microsoft/playwright) 1.66.1 (Apache-2.0). It is not part of DAV.

DAV Connect, the Android app, uses these. Only GoreeCloud UI is stored here:

| Software | Version | License | Used for |
| --- | --- | --- | --- |
| [DAVx5](https://github.com/bitfireAT/davx5-ose): synctools and 23 files of its core | 4.5.24.1 | GPL-3.0-only | Events, tasks and contacts on Android, and talking to the server |
| [dav4jvm](https://github.com/bitfireAT/dav4jvm) | 6.0.1 | MPL-2.0 | The language of calendar servers |
| [Ktor client](https://github.com/ktorio/ktor) | 3.6.2 | Apache-2.0 | Connections |
| [OkHttp](https://github.com/square/okhttp) | 5.5.1 | Apache-2.0 | Connections |
| [Nimbus OAuth 2.0 SDK](https://bitbucket.org/connect2id/oauth-2.0-sdk-with-openid-connect-extensions) and [JOSE + JWT](https://bitbucket.org/connect2id/nimbus-jose-jwt) | 11.39.1, 10.11 | Apache-2.0 | Signing in |
| [GoreeCloud Notify](https://github.com/GoreeCloud/notify): its sign-in, changed | December 2026 | [MIT](apps/connect/engine/LICENSE-notify.txt) | Signing in |
| [GoreeCloud UI](https://github.com/GoreeCloud/gc-ui), an [unchanged copy](apps/connect/vendor/gc-ui/README.md) | December 2026 | [MIT](apps/connect/vendor/gc-ui/LICENSE) | Interface |
| [Jetpack Compose](https://developer.android.com/jetpack/compose), Activity and Browser | 1.13.0, 1.10.0 | Apache-2.0 | Screens, and signing in with the phone's browser |
| [OpenTasks contract](https://github.com/dmfs/opentasks), inside synctools | | Apache-2.0 | Tasks |
| [ical4j](https://github.com/bitfireAT/ical4j) of the DAVx5 authors | 4.5.0-fix1 | BSD-3-Clause | Reads calendar files |
| [ez-vcard](https://github.com/mangstadt/ez-vcard) | 0.12.2 | BSD-2-Clause | Reads contact files |

The full list of the libraries inside the app follows before its first release.

The licenses come from each package's own metadata and license files, read on December 23 to 25, 2026. All of them allow use together with GPL-3.0-or-later.

- **[vdirsyncer](https://github.com/pimutils/vdirsyncer)** 0.21.0 (BSD-3-Clause) and what it needs are used only by one test and are not part of DAV.
- **Radicale** was made by Guillaume Ayoub, Unrud, Peter Bieringer and others. Its files say "version 3 of the License, or (at your option) any later version". The wheel that we build keeps its license file, `COPYING.md`.
- **Our changes to Radicale** leave out its web pages and make "none" the default. They are under the same license.
- **A container** also includes Alpine Linux and Python. No container is published. Before one is, its license texts and the matching source code must be offered with it.

This is a careful reading, not legal advice.

---
Internal document revision: rev.6. Last edited: 2026-12-27T05:41:07Z.
