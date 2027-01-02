# Third-party notices / Avisos de terceros

## Lucide

Los iconos de categoría que el paso `icons` genera para los payloads sin logo propio
(`scripts/mirror/icons.py`, `_CATEGORY_ART`) usan glifos de [Lucide](https://lucide.dev)
(paquete `lucide-static` 1.93.0): wrench, lock-keyhole-open, gauge, folder-open, network,
gamepad-2, rocket, puzzle y activity.

A continuación se reproduce el `LICENSE` del paquete. Además de la licencia ISC, incluye la MIT de
Feather, que solo cubre los iconos de Lucide derivados de Feather (los de su lista). Ninguno de
los nueve que se utilizan aquí está en esa lista.

```
ISC License

Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

---

The following Lucide icons are derived from the Feather project:

airplay, alert-circle, alert-octagon, alert-triangle, aperture, arrow-down-circle, arrow-down-left, arrow-down-right, arrow-down, arrow-left-circle, arrow-left, arrow-right-circle, arrow-right, arrow-up-circle, arrow-up-left, arrow-up-right, arrow-up, at-sign, calendar, cast, check, chevron-down, chevron-left, chevron-right, chevron-up, chevrons-down, chevrons-left, chevrons-right, chevrons-up, circle, clipboard, clock, code, columns, command, compass, corner-down-left, corner-down-right, corner-left-down, corner-left-up, corner-right-down, corner-right-up, corner-up-left, corner-up-right, crosshair, database, divide-circle, divide-square, dollar-sign, download, external-link, feather, frown, hash, headphones, help-circle, info, italic, key, layout, life-buoy, link-2, link, loader, lock, log-in, log-out, maximize, meh, minimize, minimize-2, minus-circle, minus-square, minus, monitor, moon, more-horizontal, more-vertical, move, music, navigation-2, navigation, octagon, pause-circle, percent, plus-circle, plus-square, plus, power, radio, rss, search, server, share, shopping-bag, sidebar, smartphone, smile, square, table-2, tablet, target, terminal, trash-2, trash, triangle, tv, type, upload, x-circle, x-octagon, x-square, x, zoom-in, zoom-out

The MIT License (MIT) (for the icons listed above)

Copyright (c) 2013-present Cole Bemis

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## ps5-payloads-atlas

`scripts/commit-generated.sh` está adaptado de
[lucaszhongsj/ps5-payloads-atlas](https://github.com/lucaszhongsj/ps5-payloads-atlas), con licencia MIT.
Se incorporó a este repo el 10-12-2026, sin anotar de qué versión o commit procedía. Su aviso de
licencia es el siguiente:

```
MIT License

Copyright (c) 2026 lucaszhongsj

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Payloads y logos de cada proyecto

Los binarios de la Release `payloads-mirror` y los logos incrustados en `icons.json` pertenecen
a sus autores y mantienen la licencia de su proyecto. La MIT de este repo no los cubre.

El mirror regenera la tabla en cada ejecución. La licencia es la que detecta la API de GitHub o de
Gitea en el repo de cada payload, con su identificador [SPDX](https://spdx.org/licenses/), y se
aplica también a su logo. Puede tomar además los siguientes valores:

- «Sin licencia»: no hay fichero de licencia en el repo. Puede que el autor la indique en otro sitio,
  por ejemplo en su README.
- «Desconocida»: hay licencia pero no se reconoce, la API de ese servidor no indica cuál es o el repo
  ya no existe.
- «Sin comprobar»: todavía no se ha podido consultar.

Los payloads sin una licencia clara no se retiran del mirror: se avisa mediante una issue y la
decisión se toma a mano.

La columna «Logo» indica la procedencia de cada icono: del repo del payload, del mirror original de
[itsPLK](https://github.com/itsPLK/ps5-payloads-mirror) o de una URL indicada en
`sources/manual/overrides.toml`. «Dibujo propio» es el de su categoría, con glifos de Lucide.

<!-- LICENSES_START -->
183 payloads, 25 de ellos sin licencia, con licencia desconocida o sin comprobar.

| Payload | Versión | Autor | Licencia | Logo |
| --- | --- | --- | --- | --- |
| [(Debug)-Force-120Hz](https://github.com/dsancalm/ps5-force-120hz/releases) | `v2.2.1` | dsancalm | Apache-2.0 | dibujo propio |
| [007-First-Light-PS5](https://github.com/theghostonline1/007-first-light-ps5/releases) | `v0.5.0` | theghostonline1 | AGPL-3.0 | de su repo |
| [AniketosHEN_2.0](https://github.com/andrew-dll/aniketoshen_2.0/releases) | `v2.1.3` | Andrew-dll | GPL-3.0 | de su repo |
| [Any-Pad-ps5](https://codeberg.org/elmonomalva0/any-pad-ps5/releases) | `v0.9.5-beta` | elmonomalva0 | GPL-3.0-or-later | de su repo |
| [AnyACE-PS5](https://github.com/blitzaceking-ux/anyace-ps5/releases) | `v0.9.3-beta` | blitzaceking-ux | GPL-3.0 | de su repo |
| [App-Title](https://github.com/porhe911/app-title/releases) | `v0.2.17` | porhe911 | GPL-3.0 | de su repo |
| [apr-emu-updater](https://github.com/tsuramatsu1/apr-emu-updater/releases) | `v2.0.6` | tsuramatsu1 | Sin licencia | dibujo propio |
| [BackPork](https://github.com/BestPig/BackPork/releases) | `0.1` | bestpig | GPL-3.0 | del mirror original |
| [BFpilot](https://github.com/ItsBlurf/BFpilot/releases) | `v0.5.2` | itsblurf | MIT | del mirror original |
| [BFplayer](https://github.com/itsblurf/bfplayer/releases) | `v0.1.0-alpha.44` | itsblurf | GPL-3.0 | de su repo |
| [BlackwireSMB](https://github.com/xxd3v3l0p3rxx/blackwiresmb/releases) | `v0.3.0-beta.3` | XXD3V3L0P3RXX | GPL-3.0 | de su repo |
| [BlueBird](https://github.com/jpemendonca/bluebird/releases) | `v1.0.0` | jpemendonca | GPL-3.0 | de su repo |
| [BlueV](https://github.com/0xz3n0x/bluev/releases) | `v0.5.0` | 0xz3n0x | GPL-3.0 | de su repo |
| [Breeze](https://github.com/miladrtx/breeze/releases) | `v1.9.2` | miladrtx | GPL-3.0 | de su repo |
| [BrowserPS5](https://github.com/ramalhoboss/browserps5/releases) | `v1.0.0-rc17` | ramalhoboss | GPL-3.0 | de su repo |
| [CALLiONE](https://github.com/grimmtroll2285-dot/callione/releases) | `v2.0.5` | grimmtroll2285-dot | GPL-3.0 | dibujo propio |
| [CheatRunner](https://github.com/notmaj0r/CheatRunner/releases) | `v0.18.2` | notmaj0r | GPL-3.0 | del mirror original |
| [ChronicLoader-PS5-Payload](https://github.com/stonedmodder/chronicloader-ps5-payload/releases) | `0.1` | StonedModder | Sin licencia | dibujo propio |
| [davinci-core](https://github.com/b4ckd0orl/davinci-core/releases) | `v1.0.1` | b4ckd0orl | Sin licencia | de su repo |
| [Disk Space Analyzer](https://github.com/igorwojda/ps5-disk-space-analyzer/releases) | `v1.7.0` | igorwojda | GPL-3.0 | del mirror original |
| [dualsense-turbo](https://github.com/x-f1reball-x/dualsense-turbo/releases) | `1.0.0` | x-f1reball-x | GPL-3.0 | de su repo |
| [elf-launcher](https://github.com/x-f1reball-x/elf-launcher/releases) | `v2.1.8` | x-f1reball-x | GPL-3.0 | de su repo |
| [elfldr](https://github.com/ps5-payload-dev/elfldr/releases) | `v0.28` | ps5-payload-dev | GPL-3.0 | del mirror original |
| [etaHEN](https://github.com/etaHEN/etaHEN/releases) | `3.0B` | etahen | GPL-3.0 | del mirror original |
| [etahen-11.00-13.60](https://github.com/gronedwaffel/etahen-11.00-13.60/releases) | `v2.5B-14x-experimental.1` | GronedWaffel | GPL-3.0 | de su repo |
| [FGG-PlayPods](https://github.com/fggstore/fgg-playpods/releases) | `1.0` | fggstore | GPL-3.0 | dibujo propio |
| [FGG-PlayPods-GUI](https://github.com/menfis911/fgg-playpods-gui/releases) | `v0.1.5` | menfis911 | GPL-3.0 | dibujo propio |
| [FileDen](https://github.com/reallesiedd/fileden/releases) | `v0.0.2` | reallesiedd | GPL-3.0 | de su repo |
| [Force-120Hz](https://github.com/dsancalm/ps5-force-120hz/releases) | `v2.2.1` | dsancalm | Apache-2.0 | dibujo propio |
| [fps-monitor-panel](https://github.com/rawalakshay/fps-monitor-panel/releases) | `v1.0.0` | rawalakshay | GPL-3.0 | de su repo |
| [FreeSync VRR Unlock](https://github.com/hadobedo/ps5-freesync-vrr-unlock/releases) | `v1.3.9` | hadobedo | GPL-3.0 | dibujo propio |
| [ftpsrv](https://github.com/ps5-payload-dev/ftpsrv/releases) | `v0.23` | ps5-payload-dev | GPL-3.0 | del mirror original |
| [ftpsrv-drakmor](https://github.com/drakmor/ftpsrv/releases) | `1.16.1-ng` | drakmor | GPL-3.0 | del mirror original |
| [ftpsrv-streamextract](https://github.com/ruinelson/ftpsrv-streamextract/releases) | `1.0.1` | RuiNelson | GPL-3.0 | dibujo propio |
| [garlic-savemgr](https://github.com/earthonion/garlic-savemgr/releases) | `v2.0.24` | earthonion | GPL-3.0 | del mirror original |
| [garlic-worker](https://github.com/earthonion/garlic-worker/releases) | `v1.7.15` | earthonion | GPL-3.0 | dibujo propio |
| [gdbsrv](https://github.com/ps5-payload-dev/gdbsrv/releases) | `v0.9` | ps5-payload-dev | GPL-3.0 | dibujo propio |
| [ghostcontrol-8bitdo](https://github.com/kh-mitya/ghostcontrol-8bitdo/releases) | `v0.8.1` | kh-mitya | GPL-3.0 | de su repo |
| [gt7-enhanced-edition](https://github.com/lowbit/gt7-enhanced-edition/releases) | `v1.2.0` | lowbit | GPL-3.0 | de su repo |
| [gta6-voice-loader](https://github.com/mixiaodiao/gta6-voice-loader/releases) | `v0.9.26.1214.2` | mixiaodiao | GPL-3.0 | dibujo propio |
| [Guardian-PS5](https://github.com/p1c4ss0/guardian-ps5/releases) | `v2.3.0` | p1c4ss0 | GPL-3.0 | dibujo propio |
| [Haul](https://github.com/dang3rzone/haul/releases) | `v2.4.3` | dang3rzone | GPL-3.0 | de su repo |
| [HearBridge-PS5](https://github.com/x-f1reball-x/hearbridge-ps5/releases) | `v1.5.3` | x-f1reball-x | GPL-3.0 | de su repo |
| [hush](https://github.com/disco-trooper/hush/releases) | `v1.1.1` | disco-trooper | GPL-3.0 | de su repo |
| [kabuki-ps5](https://github.com/stupiditytries/kabuki-ps5/releases) | `v0.2.0-rc.1` | stupiditytries | GPL-3.0 | dibujo propio |
| [Kacpers-PS5-Account-Activator](https://github.com/kacperfr/kacpers-ps5-account-activator/releases) | `v2.2.0-14.xx` | kacperfr | GPL-3.0 | dibujo propio |
| [KeepAwake](https://github.com/mortyzip/keepawake/releases) | `v1.5.0` | mortyzip | MIT | dibujo propio |
| [klogsrv](https://github.com/ps5-payload-dev/klogsrv/releases) | `v0.9` | ps5-payload-dev | GPL-3.0 | del mirror original |
| [kraken-mount](https://github.com/quer3q/kraken-mount/releases) | `v0.6.5` | quer3q | GPL-3.0 | de su repo |
| [kstuff-lite](https://github.com/EchoStretch/kstuff-lite/releases) | `v1.11` | echostretch | Sin licencia | del mirror original |
| [kstuff-lite-drakmor](https://github.com/drakmor/kstuff-lite/releases) | `1.2-dr-test2` | drakmor | Sin licencia | dibujo propio |
| [kstuff-ng](https://github.com/EchoStretch/kstuff-ng/releases) | `v1.06` | echostretch | GPL-3.0 | del mirror original |
| [kstuff-ng (FW 14.xx)](https://github.com/EchoStretch/kstuff-ng/releases) | `v1.06` | echostretch | GPL-3.0 | dibujo propio |
| [kstuff-ng-14.xx](https://github.com/fenix46/kstuff-ng-14.xx/releases) | `v0.2.0` | Fenix46 | GPL-3.0 | de su repo |
| [kstuff-ng-p2k](https://github.com/pharaoh2k/kstuff-ng-p2k/releases) | `v1.06-p2k.5` | pharaoh2k | GPL-3.0 | dibujo propio |
| [Lapy-JB-Daemon](https://github.com/itsPLK/PS5-Lapy-JB-Daemon/releases) | `v1.2` | itsplk | Desconocida | dibujo propio |
| [leonida-enhanced-edition](https://github.com/lowbit/leonida-enhanced-edition/releases) | `v3.4.0` | lowbit | Sin licencia | de su repo |
| [LiveShell](https://github.com/ZiZc3/LiveShell/releases) | `v1.7.0` | zizc3 | GPL-3.0 | del mirror original |
| [LPZ-Framegen](https://github.com/lilpez/lpz-framegen/releases) | `v2.0` | Lilpez | GPL-3.0 | dibujo propio |
| [MemDBG](https://github.com/seregonwar/memdbg/releases) | `nightly-20261112-g6e31144` | seregonwar | GPL-3.0 | de su repo |
| [nanoDNS](https://github.com/drakmor/nanoDNS/releases) | `0.4a` | drakmor | GPL-3.0 | del mirror original |
| [NeoEnabler](https://github.com/gasb07/NeoEnabler/releases) | `v0.9.2` | gasb07 | GPL-3.0 | del mirror original |
| [netblocker](https://github.com/prastegar/netblocker/releases) | `v0.10.1` | prastegar | Desconocida | de su repo |
| [nexHEN](https://github.com/itsjokerzz/nexhen/releases) | `v2.00` | itsjokerzz | GPL-3.0 | de su repo |
| [np-fake-signin](https://github.com/earthonion/np-fake-signin/releases) | `v1.5` | earthonion | Sin licencia | dibujo propio |
| [Nuvio-PS5](https://github.com/theghostonline1/nuvio-ps5/releases) | `v1.9.2` | theghostonline1 | GPL-3.0 | de su repo |
| [OmniPad-CE](https://github.com/jpemendonca/omnipad-ce/releases) | `v1.7.7` | jpemendonca | GPL-3.0 | de su repo |
| [OmniPad-PS5](https://github.com/diegobarbosaa/omnipad-ps5/releases) | `v1.0.4-hotfix1` | diegobarbosaa | GPL-3.0 | dibujo propio |
| [onionHEN](https://github.com/aydencharles/onionHEN/releases) | `v1.1.0` | aydencharles | Sin licencia | del mirror original |
| [OpenLeonidaMenu](https://github.com/jamesst20/openleonidamenu/releases) | `v0.8.3-menu` | jamesst20 | MIT | dibujo propio |
| [OpenPSApp](https://github.com/marcelorsdd/openpsapp/releases) | `v0.3.6` | marcelorsdd | GPL-3.0 | de su repo |
| [orangehud](https://github.com/0xz3n0x/orangehud/releases) | `v1.2.0` | 0xz3n0x | GPL-3.0 | de su repo |
| [orbit-play-ps5](https://github.com/saawant12/orbit-play-ps5/releases) | `v0.8.1` | saawant12 | AGPL-3.0 | del mirror original |
| [pbz-fg](https://github.com/newheath/pbz-fg/releases) | `v0.4.3` | newHeath | GPL-3.0 | dibujo propio |
| [PIZZA-HEN](https://github.com/michele-m-media/pizza-hen/releases) | `v2.00` | michele-m-media | GPL-3.0 | de su repo |
| [PKG-Manager](https://github.com/itsPLK/ps5-pkg-manager/releases) | `v1.5.2` | itsplk | GPL-3.0 | del mirror original |
| [plancia](https://github.com/nakashiko/plancia/releases) | `v0.22` | nakashiko | GPL-3.0 | de su repo |
| [PlayTime](https://github.com/ghost1372/playtime/releases) | `v1.0.0` | ghost1372 | MIT | dibujo propio |
| [pldmgr](https://github.com/itsPLK/pldmgr/releases) | `v0.6.7` | itsplk | GPL-3.0 | del mirror original |
| [pLinux5-NG](https://github.com/plabs5/plinux5-ng/releases) | `v0.1.0` | pLabs5 | AGPL-3.0 | dibujo propio |
| [PoorDS4](https://github.com/itsblurf/poords4/releases) | `v0.3.0` | itsblurf | GPL-3.0 | dibujo propio |
| [PrefBar](https://github.com/X1NONs/PrefBar/releases) | `v0.4.2` | x1nons | GPL-3.0 | del mirror original |
| [ProsperoMgr](https://github.com/notmaj0r/prosperomgr/releases) | `v1.2.2` | notmaj0r | GPL-3.0 | de su repo |
| [ProsperoSunshine](https://github.com/darkatek7/prosperosunshine/releases) | `v1.0.0` | Darkatek7 | GPL-3.0 | de su repo |
| [ps-patch-system](https://github.com/illusionyy/ps-patch-system/releases) | `2026.12.08` | illusionyy | Apache-2.0 | del mirror original |
| [PS-Play](https://github.com/mounirhero/ps-play/releases) | `2.1` | mounirhero | GPL-3.0 | de su repo |
| [ps4mount](https://github.com/gasb07/ps4mount/releases) | `v0.8.1` | gasb07 | GPL-3.0 | del mirror original |
| [ps5-60FPS](https://github.com/eladharels/ps5-60fps/releases) | `v1.0.0` | eladharels | Sin licencia | de su repo |
| [ps5-account-tools](https://github.com/mangoscango/ps5-account-tools/releases) | `v1.4` | mangoscango | GPL-3.0 | dibujo propio |
| [ps5-airplay](https://github.com/rodri0x/ps5-airplay/releases) | `v0.1.2` | rodri0x | GPL-3.0 | de su repo |
| [ps5-app-dumper](https://github.com/EchoStretch/ps5-app-dumper/releases) | `v2.10` | echostretch | Sin licencia | del mirror original |
| [ps5-aria2](https://github.com/owendswang/ps5-aria2/releases) | `v1.37.0-3` | owendswang | GPL-2.0 | dibujo propio |
| [ps5-backup-center](https://github.com/consolecenterstudio/ps5-backup-center/releases) | `v3.3.0` | consolecenterstudio | GPL-3.0 | de su repo |
| [PS5-Cleanup](https://github.com/xxbneutzernamexx/ps5-cleanup/releases) | `v2.0` | xXBneutzerNameXx | GPL-3.0 | de su repo |
| [PS5-Control-Hub](https://github.com/coru182/ps5-control-hub/releases) | `v0.29` | coru182 | GPL-3.0 | de su repo |
| [ps5-date-time-sync](https://github.com/kerrdec97/ps5-date-time-sync/releases) | `v1.1.0` | kerrdec97 | Sin licencia | del mirror original |
| [ps5-dualsense-deadzone](https://github.com/iziman127/ps5-dualsense-deadzone/releases) | `v0.1` | iziman127 | GPL-3.0 | dibujo propio |
| [ps5-dualsense-overlay](https://github.com/erickdavestech/ps5-dualsense-overlay/releases) | `v1.0.1` | erickdavestech | GPL-3.0 | dibujo propio |
| [ps5-dump-forge](https://github.com/quer3q/ps5-dump-forge/releases) | `v0.7.4` | quer3q | GPL-3.0 | del mirror original |
| [ps5-exporter](https://github.com/Marice/ps5-exporter/releases) | `v0.3.2` | marice | GPL-3.0 | del mirror original |
| [ps5-fan-control](https://github.com/owendswang/ps5-fan-control/releases) | `v0.3` | owendswang | GPL-3.0 | dibujo propio |
| [ps5-fgng](https://github.com/swordpdf/ps5-fgng/releases) | `v1.0.1` | Swordpdf | GPL-3.0 | dibujo propio |
| [ps5-fgng (LSFG 4.0)](https://github.com/swordpdf/ps5-fgng/releases) | `v1.0.1` | swordpdf | GPL-3.0 | dibujo propio |
| [PS5-File-Explorer](https://github.com/juma-sayeh/ps5-file-explorer/releases) | `file-explorer-v0.2.1` | juma-sayeh | Sin licencia | de su repo |
| [ps5-fullscreen-enabler](https://github.com/rdx-sci01/ps5-fullscreen-enabler/releases) | `v0.1.4` | rdx-sci01 | GPL-3.0 | dibujo propio |
| [PS5-Game-Compressor](https://github.com/gcoding97/ps5-game-compressor/releases) | `v1.1.1` | gcoding97 | Sin licencia | de su repo |
| [PS5-Game-Updater](https://github.com/theghostonline1/ps5-game-updater/releases) | `v1.1.2` | theghostonline1 | GPL-3.0 | de su repo |
| [ps5-hass-payload](https://github.com/phynix88/ps5-hass-payload/releases) | `v0.4.2` | phynix88 | GPL-3.0 | dibujo propio |
| [ps5-heatline](https://github.com/junmoxiaoqiu/ps5-heatline/releases) | `v0.1.1` | junmoxiaoqiu | GPL-3.0 | de su repo |
| [ps5-hltb (heydemoura)](https://github.com/heydemoura/ps5-hltb/releases) | `v0.3.1` | heydemoura | GPL-3.0 | dibujo propio |
| [PS5-HLTB (natkokrasevac)](https://github.com/natkokrasevac/ps5-hltb/releases) | `v1.3.1` | natkokrasevac | MIT | de su repo |
| [ps5-home](https://github.com/eduruiz/ps5-home/releases) | `v0.2.1` | Eduruiz | GPL-3.0 | de su repo |
| [ps5-home-recorder](https://github.com/make-it-goddamn-work/ps5-home-recorder/releases) | `v1.0.0` | fitzypopper | GPL-3.0 | de su repo |
| [ps5-homeassistant](https://github.com/Marice/ps5-homeassistant/releases) | `v0.3.0` | marice | GPL-3.0 | del mirror original |
| [ps5-hud-dualsense-overlay](https://github.com/erickdavestech/ps5-hud-dualsense-overlay/releases) | `v1.0.0` | erickdavestech | GPL-3.0 | dibujo propio |
| [ps5-linux-loader](https://github.com/ps5-linux/ps5-linux-loader/releases) | `v2.6` | ps5-linux | GPL-3.0 | del mirror original |
| [PS5-LiteJB](https://github.com/edigax/ps5-litejb/releases) | `v1.0.3` | edigax | GPL-3.0 | de su repo |
| [PS5-LZ4-Compression](https://github.com/theghostonline1/ps5-lz4-compression/releases) | `v1.6.6` | theghostonline | GPL-3.0 | de su repo |
| [ps5-mcp](https://github.com/darkatek7/ps5-mcp/releases) | `v0.5.0` | darkatek7 | GPL-3.0 | dibujo propio |
| [PS5-Media-Gallery-Payload](https://github.com/yahballon/ps5-media-gallery-payload/releases) | `v0.1.3` | yahballon | GPL-3.0 | dibujo propio |
| [ps5-medic-ui-tool](https://github.com/strongt1me/ps5-medic-ui-tool/releases) | `v0.7.1` | strongt1me | GPL-3.0 | de su repo |
| [ps5-memcard](https://github.com/heydemoura/ps5-memcard/releases) | `v0.6.0` | heydemoura | GPL-3.0 | de su repo |
| [PS5-NetDis](https://github.com/eladharels/ps5-netdis/releases) | `v1.0.0` | eladharels | Sin licencia | de su repo |
| [PS5-NTFS-BROWSER](https://github.com/abcde6543/ps5-ntfs-browser/releases) | `v1.4.0` | abcde6543 | GPL-3.0 | dibujo propio |
| [ps5-patchdl](https://github.com/knutwurst/ps5-patchdl/releases) | `v0.3.22` | knutwurst | GPL-3.0 | de su repo |
| [ps5-payload-manager](https://github.com/corgan2222/ps5-payload-manager/releases) | `v0.7.8` | corgan2222 | GPL-3.0 | de su repo |
| [ps5-playtime-tracker](https://github.com/gowithme-club/ps5-playtime-tracker/releases) | `v1.7.0` | gowithme-club | MIT | de su repo |
| [ps5-questLamp](https://github.com/rdx-sci01/ps5-questlamp/releases) | `v0.3.4` | rdx-sci01 | GPL-3.0 | dibujo propio |
| [ps5-seqmgr](https://github.com/natedogg118/ps5-seqmgr/releases) | `v1.0.0` | natedogg118 | GPL-3.0 | de su repo |
| [ps5-signal](https://github.com/marice/ps5-signal/releases) | `v0.2.1` | Marice | GPL-3.0 | dibujo propio |
| [ps5-smbd](https://github.com/Marice/ps5-smbd/releases) | `v0.3.0` | marice | GPL-3.0 | del mirror original |
| [ps5-spotify-card](https://github.com/maksio2019/ps5-spotify-card/releases) | `v0.7.0` | maksio2019 | MIT | dibujo propio |
| [PS5-Suite](https://github.com/manos555555/ps5-suite/releases) | `v8.3.4` | manos555555 | GPL-3.0 | de su repo |
| [ps5-syslang](https://github.com/owendswang/ps5-syslang/releases) | `v0.3` | owendswang | GPL-3.0 | dibujo propio |
| [PS5-TabShifter](https://github.com/xvvulcanvx/ps5-tabshifter/releases) | `v1.4.0` | xvvulcanvx | Sin licencia | dibujo propio |
| [ps5-tailscale (holdmysocks)](https://github.com/holdmysocks/ps5-tailscale/releases) | `v0.7.6` | holdmysocks | GPL-3.0 | de su repo |
| [ps5-tailscale (neokuze)](https://github.com/neokuze/ps5-tailscale/releases) | `1.0.0` | neokuze | GPL-3.0 | de su repo |
| [ps5-theme](https://github.com/blaze414/ps5-theme/releases) | `v2.05` | blaze414 | GPL-3.0 | de su repo |
| [PS5-Thermal-Doctor](https://github.com/jlozde/ps5-thermal-doctor/releases) | `v0.2.3` | jlozde | Desconocida | de su repo |
| [ps5-unicontroller](https://github.com/tiancheng91/ps5-unicontroller/releases) | `v0.2.0` | tiancheng91 | GPL-3.0 | de su repo |
| [ps5-usb-vol-max](https://github.com/fiqiri-arifi/ps5-usb-vol-max/releases) | `v1.0.0` | Fiqiri-Arifi | GPL-3.0 | dibujo propio |
| [ps5-vicefx](https://github.com/windystrife/ps5-vicefx/releases) | `v1.1.2` | windystrife | GPL-3.0 | de su repo |
| [ps5-web-browser-fullscreen](https://github.com/owendswang/ps5-web-browser-fullscreen/releases) | `v0.1b` | owendswang | GPL-3.0 | del mirror original |
| [ps5-web-file-manager](https://github.com/owendswang/ps5-web-file-manager/releases) | `v1.19` | owendswang | GPL-3.0 | del mirror original |
| [ps5-wled-ambient](https://github.com/mjasadi72/ps5-wled-ambient/releases) | `v1.0.1` | MJAsadi72 | GPL-3.0 | dibujo propio |
| [ps5_appcache_remove](https://github.com/techsociology/ps5_appcache_remove/releases) | `v1.0.1` | Techsociology | GPL-3.0 | dibujo propio |
| [PS5_DevTools](https://github.com/griches/ps5_devtools/releases) | `v0.1.0` | griches | GPL-3.0 | dibujo propio |
| [ps5_download_manager](https://github.com/techsociology/ps5_download_manager/releases) | `v0.1.1` | Techsociology | GPL-3.0 | de su repo |
| [PS5Console](https://github.com/junleb/ps5console/releases) | `6.5.1` | junleb | Sin licencia | dibujo propio |
| [ps5debug-NG](https://github.com/Pharaoh2k/ps5debug-NG/releases) | `1.3.5` | pharaoh2k | GPL-3.0 | del mirror original |
| [PS5Diag](https://github.com/tojala1998/ps5diag/releases) | `v1.0.1` | tojala1998 | MIT | dibujo propio |
| [PS5HomeScreenManager](https://github.com/lazyboy6791/ps5homescreenmanager/releases) | `v2.5` | lazyboy6791 | GPL-3.0 | de su repo |
| [PS5Save](https://github.com/heni0xyz/PS5Save/releases) | `v4` | heni0xyz | GPL-3.0 | del mirror original |
| [ps5tailscale](https://github.com/atreus04-gg/ps5tailscale/releases) | `v1.0.3-beta` | atreus04-gg | GPL-3.0 | de su repo |
| [ps5upload](https://github.com/phantomptr/ps5upload/releases) | `v14.0.26` | phantomptr | GPL-3.0 | del mirror original |
| [psstats](https://github.com/chongchonghaoman/psstats/releases) | `v0.3.5` | chongchonghaoman | MIT | de su repo |
| [PSWloader](https://github.com/mr-Native/PSWloader/releases) | `v1.4.4` | mr-native | Desconocida | del mirror original |
| [rdr2-60fps-runtime-patcher](https://github.com/armanate/rdr2-60fps-runtime-patcher/releases) | `v2.0` | armanate | Desconocida | dibujo propio |
| [RecompStore](https://github.com/elripalda/recompstore/releases) | `v4.0.3` | elripalda | GPL-3.0 | de su repo |
| [ShadowMountPlus](https://github.com/drakmor/ShadowMountPlus/releases) | `1.17beta13b` | drakmor | GPL-3.0 | del mirror original |
| [ShadowRipper](https://github.com/muhammad939/shadowripper/releases) | `v1.0.3` | Muhammad939 | Apache-2.0 | dibujo propio |
| [shsrv](https://github.com/ps5-payload-dev/shsrv/releases) | `v0.20` | ps5-payload-dev | GPL-3.0 | del mirror original |
| [spotless](https://github.com/abhi245y/spotless/releases) | `v0.2.0-beta` | abhi245y | GPL-3.0 | de su repo |
| [store-autoloader](https://github.com/natkokrasevac/store-autoloader/releases) | `v0.9.1` | natkokrasevac | Sin licencia | dibujo propio |
| [tailscale-ps5](https://github.com/icepuente/tailscale-ps5/releases) | `v0.1.0` | icepuente | GPL-3.0 | dibujo propio |
| [unrar-ps5](https://github.com/bizkut/unrar-ps5/releases) | `v1.4.0` | bizkut | Sin licencia | dibujo propio |
| [VI-Patch](https://github.com/zizc3/vi-patch/releases) | `v1.9.5` | ZiZc3 | Sin licencia | de su repo |
| [VI.QSSR](https://github.com/clippy95/vi.qssr/releases) | `b12` | Clippy95 | GPL-3.0 | dibujo propio |
| [ViceHUD-Native](https://github.com/vyouweiyou/vicehud-native/releases) | `v0.14.0` | vyouweiyou | MIT | dibujo propio |
| [ViceHUD-Native (a872617)](https://github.com/a872617/vicehud-native/releases) | `v1.1.42` | a872617 | MIT | dibujo propio |
| [ViceTuner](https://github.com/hsgod/vicetuner/releases) | `v2.4.4` | HSgod | GPL-3.0 | de su repo |
| [VIModLoader](https://github.com/flashierpeak/vimodloader/releases) | `beta-0.36.2` | flashierpeak | GPL-3.0 | de su repo |
| [WebKit-Autoloader-Installer](https://github.com/itsPLK/ps5-webkit-autoloader/releases) | `v0.9.1` | itsplk | GPL-3.0 | del mirror original |
| [websrv](https://github.com/ps5-payload-dev/websrv/releases) | `v0.34` | ps5-payload-dev | GPL-3.0 | del mirror original |
| [WelcomeHub](https://github.com/hsgod/welcomehub/releases) | `v2.0.3` | hsgod | GPL-3.0 | dibujo propio |
| [WelcomeHubActivator](https://github.com/ghost1372/WelcomeHubActivator/releases) | `v1.4.0` | ghost1372 | MIT | del mirror original |
| [wfm-7zip-helper](https://github.com/owendswang/wfm-7zip-helper/releases) | `v26.07-0` | owendswang | Sin licencia | dibujo propio |
| [y2jb-update-blocker](https://github.com/epinorr/y2jb-update-blocker/releases) | `v1.0.2` | epinorr | GPL-3.0 | dibujo propio |
| [YetAnotherControllerEnabler](https://github.com/megacadedev/yetanothercontrollerenabler/releases) | `v0.0.1` | megacadedev | GPL-3.0 | dibujo propio |
| [ytps5-sponsorblock](https://github.com/mastershivnath007/ytps5-sponsorblock/releases) | `v1.4.0` | MasterShivnath007 | GPL-3.0 | de su repo |
| [YTune](https://github.com/tonitsu-oss/ytune/releases) | `v0.3.3` | tonitsu-oss | GPL-3.0 | dibujo propio |
| [zftpd](https://github.com/seregonwar/zftpd/releases) | `v1.9.0` | seregonwar | MIT | del mirror original |
| [zsshd](https://github.com/jinxcase000/zsshd/releases) | `v0.8.1` | jinxcase000 | MIT | dibujo propio |
<!-- LICENSES_END -->

Los autores que quieran que se retire algún contenido pueden solicitarlo mediante una issue.
