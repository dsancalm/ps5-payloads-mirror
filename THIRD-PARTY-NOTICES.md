# Third-party notices / Avisos de terceros

## Lucide

Los iconos de categoría que el paso `icons` genera para los payloads sin logo propio
(`scripts/mirror/icons.py`, `_CATEGORY_ART`) usan glifos de [Lucide](https://lucide.dev)
(paquete `lucide-static` 1.93.0): wrench, lock-keyhole-open, gauge, folder-open, network,
gamepad-2, rocket, puzzle y activity.

Abajo va el `LICENSE` del paquete, copiado tal cual. Además de la licencia ISC trae la MIT de
Feather, que solo cubre los iconos de Lucide que salen de Feather (los de su lista). Ninguno de
los nueve que usamos está en esa lista.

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
Entró en este repo el 10-12-2026, sin apuntar de qué versión o commit salía. Su aviso:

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

Los binarios de la Release `payloads-mirror` y los logos incrustados en `icons.json` son de sus
autores y mantienen la licencia de su proyecto. La MIT de este repo no los cubre.

La tabla la rehace el mirror en cada ejecución. La licencia es la que detecta la API de GitHub o de
Gitea en el repo de cada payload, con su identificador [SPDX](https://spdx.org/licenses/), y vale
también para su logo:

- «Sin licencia»: no hay fichero de licencia en el repo. Puede que el autor la ponga en otro sitio,
  por ejemplo en su README.
- «Desconocida»: hay licencia pero no se reconoce, ese servidor no la da por su API o el repo ya no
  existe.
- «Sin comprobar»: todavía no se ha podido mirar.

Que un payload no tenga licencia clara no lo saca del mirror: se avisa con una issue y se decide a
mano.

La columna «Logo» dice de dónde sale cada icono: del repo del payload, del mirror original de
[itsPLK](https://github.com/itsPLK/ps5-payloads-mirror) o de una URL puesta en
`sources/manual/overrides.toml`. «Dibujo propio» es el de su categoría, con glifos de Lucide.

<!-- LICENSES_START -->
110 payloads, 110 de ellos sin licencia, con licencia desconocida o sin comprobar.

| Payload | Versión | Autor | Licencia | Logo |
| --- | --- | --- | --- | --- |
| [(Debug)-Force-120Hz](https://github.com/dsancalm/ps5-force-120hz/releases) | `v2.0.0` | dsancalm | Sin comprobar | dibujo propio |
| [Any-Pad-ps5](https://codeberg.org/elmonomalva0/any-pad-ps5/releases) | `v0.9.5-beta` | elmonomalva0 | Sin comprobar | de su repo |
| [apr-emu-updater](https://github.com/tsuramatsu1/apr-emu-updater/releases) | `v2.0.6` | tsuramatsu1 | Sin comprobar | dibujo propio |
| [BackPork](https://github.com/BestPig/BackPork/releases) | `0.1` | bestpig | Sin comprobar | del mirror original |
| [BFpilot](https://github.com/ItsBlurf/BFpilot/releases) | `v0.5.1` | itsblurf | Sin comprobar | del mirror original |
| [BFplayer](https://github.com/itsblurf/bfplayer/releases) | `v0.1.0-alpha.44` | itsblurf | Sin comprobar | de su repo |
| [BlackwireSMB](https://github.com/xxd3v3l0p3rxx/blackwiresmb/releases) | `v0.3.0-beta.3` | XXD3V3L0P3RXX | Sin comprobar | de su repo |
| [Breeze](https://github.com/miladrtx/breeze/releases) | `v1.9.1` | MiladRTX | Sin comprobar | de su repo |
| [BrowserPS5](https://github.com/ramalhoboss/browserps5/releases) | `v1.0.0-rc17` | ramalhoboss | Sin comprobar | de su repo |
| [CALLiONE](https://github.com/grimmtroll2285-dot/callione/releases) | `v2.0.5` | grimmtroll2285-dot | Sin comprobar | dibujo propio |
| [CheatRunner](https://github.com/notmaj0r/CheatRunner/releases) | `v0.18.1` | notmaj0r | Sin comprobar | del mirror original |
| [ChronicLoader-PS5-Payload](https://github.com/stonedmodder/chronicloader-ps5-payload/releases) | `0.1` | StonedModder | Sin comprobar | dibujo propio |
| [davinci-core](https://github.com/b4ckd0orl/davinci-core/releases) | `v1.0.1` | b4ckd0orl | Sin comprobar | de su repo |
| [Disk Space Analyzer](https://github.com/igorwojda/ps5-disk-space-analyzer/releases) | `v1.6.2` | igorwojda | Sin comprobar | del mirror original |
| [elfldr](https://github.com/ps5-payload-dev/elfldr/releases) | `v0.28` | ps5-payload-dev | Sin comprobar | del mirror original |
| [etaHEN](https://github.com/etaHEN/etaHEN/releases) | `2.5B` | etahen | Sin comprobar | del mirror original |
| [etahen-11.00-13.60](https://github.com/gronedwaffel/etahen-11.00-13.60/releases) | `v2.5B-14x-experimental.1` | GronedWaffel | Sin comprobar | de su repo |
| [Force-120Hz](https://github.com/dsancalm/ps5-force-120hz/releases) | `v2.0.0` | dsancalm | Sin comprobar | dibujo propio |
| [FreeSync VRR Unlock](https://github.com/hadobedo/ps5-freesync-vrr-unlock/releases) | `v1.3.7` | hadobedo | Sin comprobar | dibujo propio |
| [ftpsrv](https://github.com/ps5-payload-dev/ftpsrv/releases) | `v0.23` | ps5-payload-dev | Sin comprobar | del mirror original |
| [ftpsrv-drakmor](https://github.com/drakmor/ftpsrv/releases) | `1.16-ng-stable` | drakmor | Sin comprobar | del mirror original |
| [ftpsrv-streamextract](https://github.com/ruinelson/ftpsrv-streamextract/releases) | `1.0.1` | RuiNelson | Sin comprobar | dibujo propio |
| [garlic-savemgr](https://github.com/earthonion/garlic-savemgr/releases) | `v2.0.8` | earthonion | Sin comprobar | del mirror original |
| [garlic-worker](https://github.com/earthonion/garlic-worker/releases) | `v1.7.11` | earthonion | Sin comprobar | dibujo propio |
| [gdbsrv](https://github.com/ps5-payload-dev/gdbsrv/releases) | `v0.9` | ps5-payload-dev | Sin comprobar | dibujo propio |
| [gta6-voice-loader](https://github.com/mixiaodiao/gta6-voice-loader/releases) | `v0.9.26.1214.2` | mixiaodiao | Sin comprobar | dibujo propio |
| [Haul](https://github.com/dang3rzone/haul/releases) | `v2.4.2` | dang3rzone | Sin comprobar | de su repo |
| [HearBridge-PS5](https://github.com/x-f1reball-x/hearbridge-ps5/releases) | `v1.5.1` | x-f1reball-x | Sin comprobar | de su repo |
| [hush](https://github.com/disco-trooper/hush/releases) | `v1.1.1` | disco-trooper | Sin comprobar | de su repo |
| [kabuki-ps5](https://github.com/stupiditytries/kabuki-ps5/releases) | `v0.2.0-rc.1` | stupiditytries | Sin comprobar | dibujo propio |
| [KeepAwake](https://github.com/mortyzip/keepawake/releases) | `v1.5.0` | mortyzip | Sin comprobar | dibujo propio |
| [klogsrv](https://github.com/ps5-payload-dev/klogsrv/releases) | `v0.9` | ps5-payload-dev | Sin comprobar | del mirror original |
| [kraken-mount](https://github.com/quer3q/kraken-mount/releases) | `v0.6.2` | quer3q | Sin comprobar | de su repo |
| [kstuff-lite](https://github.com/EchoStretch/kstuff-lite/releases) | `v1.11` | echostretch | Sin comprobar | del mirror original |
| [kstuff-lite-drakmor](https://github.com/drakmor/kstuff-lite/releases) | `1.2-dr-test2` | drakmor | Sin comprobar | dibujo propio |
| [kstuff-ng](https://github.com/EchoStretch/kstuff-ng/releases) | `v1.05` | echostretch | Sin comprobar | del mirror original |
| [Lapy-JB-Daemon](https://github.com/itsPLK/PS5-Lapy-JB-Daemon/releases) | `v1.2` | itsplk | Sin comprobar | dibujo propio |
| [LiveShell](https://github.com/ZiZc3/LiveShell/releases) | `v1.7.0` | zizc3 | Sin comprobar | del mirror original |
| [LPZ-Framegen](https://github.com/lilpez/lpz-framegen/releases) | `v2.0` | Lilpez | Sin comprobar | dibujo propio |
| [MemDBG](https://github.com/seregonwar/memdbg/releases) | `nightly-20261112-g6e31144` | seregonwar | Sin comprobar | de su repo |
| [nanoDNS](https://github.com/drakmor/nanoDNS/releases) | `0.4` | drakmor | Sin comprobar | del mirror original |
| [NeoEnabler](https://github.com/gasb07/NeoEnabler/releases) | `v0.8.0` | gasb07 | Sin comprobar | del mirror original |
| [nexHEN](https://github.com/itsjokerzz/nexhen/releases) | `v1.10` | ItsJokerZz | Sin comprobar | de su repo |
| [OmniPad-PS5](https://github.com/diegobarbosaa/omnipad-ps5/releases) | `v1.0.4-hotfix1` | diegobarbosaa | Sin comprobar | dibujo propio |
| [onionHEN](https://github.com/aydencharles/onionHEN/releases) | `v1.0.0-beta9` | aydencharles | Sin comprobar | del mirror original |
| [orbit-play-ps5](https://github.com/saawant12/orbit-play-ps5/releases) | `v0.8.1` | saawant12 | Sin comprobar | del mirror original |
| [PIZZA-HEN](https://github.com/michele-m-media/pizza-hen/releases) | `v2.00` | michele-m-media | Sin comprobar | de su repo |
| [PKG-Manager](https://github.com/itsPLK/ps5-pkg-manager/releases) | `v1.5.1` | itsplk | Sin comprobar | del mirror original |
| [pldmgr](https://github.com/itsPLK/pldmgr/releases) | `v0.6.6` | itsplk | Sin comprobar | del mirror original |
| [pLinux5-NG](https://github.com/plabs5/plinux5-ng/releases) | `v0.1.0` | pLabs5 | Sin comprobar | dibujo propio |
| [PoorDS4](https://github.com/itsblurf/poords4/releases) | `v0.3.0` | itsblurf | Sin comprobar | dibujo propio |
| [PrefBar](https://github.com/X1NONs/PrefBar/releases) | `v0.4.0` | x1nons | Sin comprobar | del mirror original |
| [ProsperoMgr](https://github.com/notmaj0r/prosperomgr/releases) | `v1.2.1` | notmaj0r | Sin comprobar | de su repo |
| [ProsperoSunshine](https://github.com/darkatek7/prosperosunshine/releases) | `v0.9.4` | Darkatek7 | Sin comprobar | de su repo |
| [ps-patch-system](https://github.com/illusionyy/ps-patch-system/releases) | `2026.12.08` | illusionyy | Sin comprobar | del mirror original |
| [PS-Play](https://github.com/mounirhero/ps-play/releases) | `2.1` | mounirhero | Sin comprobar | de su repo |
| [ps4mount](https://github.com/gasb07/ps4mount/releases) | `v0.8.0` | gasb07 | Sin comprobar | del mirror original |
| [ps5-60FPS](https://github.com/eladharels/ps5-60fps/releases) | `v1.0.0` | eladharels | Sin comprobar | de su repo |
| [ps5-account-tools](https://github.com/mangoscango/ps5-account-tools/releases) | `v1.3` | mangoscango | Sin comprobar | dibujo propio |
| [ps5-airplay](https://github.com/rodri0x/ps5-airplay/releases) | `v0.1.2` | rodri0x | Sin comprobar | de su repo |
| [ps5-app-dumper](https://github.com/EchoStretch/ps5-app-dumper/releases) | `v2.10` | echostretch | Sin comprobar | del mirror original |
| [ps5-aria2](https://github.com/owendswang/ps5-aria2/releases) | `v1.37.0-3` | owendswang | Sin comprobar | dibujo propio |
| [PS5-Cleanup](https://github.com/xxbneutzernamexx/ps5-cleanup/releases) | `v1.8` | xXBneutzerNameXx | Sin comprobar | de su repo |
| [PS5-Control-Hub](https://github.com/coru182/ps5-control-hub/releases) | `v0.26` | coru182 | Sin comprobar | de su repo |
| [ps5-date-time-sync](https://github.com/kerrdec97/ps5-date-time-sync/releases) | `v1.0.0` | kerrdec97 | Sin comprobar | del mirror original |
| [ps5-dump-forge](https://github.com/quer3q/ps5-dump-forge/releases) | `v0.7.2` | quer3q | Sin comprobar | del mirror original |
| [ps5-exporter](https://github.com/Marice/ps5-exporter/releases) | `v0.3.2` | marice | Sin comprobar | del mirror original |
| [ps5-fan-control](https://github.com/owendswang/ps5-fan-control/releases) | `v0.3` | owendswang | Sin comprobar | dibujo propio |
| [ps5-fgng](https://github.com/swordpdf/ps5-fgng/releases) | `v1.0.0` | Swordpdf | Sin comprobar | dibujo propio |
| [ps5-fgng (LSFG 4.0)](https://github.com/swordpdf/ps5-fgng/releases) | `v1.0.0` | swordpdf | Sin comprobar | dibujo propio |
| [PS5-File-Explorer](https://github.com/juma-sayeh/ps5-file-explorer/releases) | `file-explorer-v0.2.1` | juma-sayeh | Sin comprobar | de su repo |
| [PS5-Game-Compressor](https://github.com/gcoding97/ps5-game-compressor/releases) | `v1.1.1` | gcoding97 | Sin comprobar | de su repo |
| [ps5-homeassistant](https://github.com/Marice/ps5-homeassistant/releases) | `v0.3.0` | marice | Sin comprobar | del mirror original |
| [ps5-linux-loader](https://github.com/ps5-linux/ps5-linux-loader/releases) | `v2.5` | ps5-linux | Sin comprobar | del mirror original |
| [ps5-patchdl](https://github.com/knutwurst/ps5-patchdl/releases) | `v0.3.18` | knutwurst | Sin comprobar | de su repo |
| [ps5-signal](https://github.com/marice/ps5-signal/releases) | `v0.2.1` | Marice | Sin comprobar | dibujo propio |
| [ps5-smbd](https://github.com/Marice/ps5-smbd/releases) | `v0.3.0` | marice | Sin comprobar | del mirror original |
| [ps5-syslang](https://github.com/owendswang/ps5-syslang/releases) | `v0.3` | owendswang | Sin comprobar | dibujo propio |
| [PS5-TabShifter](https://github.com/xvvulcanvx/ps5-tabshifter/releases) | `v1.4.0` | xvvulcanvx | Sin comprobar | dibujo propio |
| [ps5-tailscale (holdmysocks)](https://github.com/holdmysocks/ps5-tailscale/releases) | `v0.7.6` | holdmysocks | Sin comprobar | de su repo |
| [ps5-tailscale (neokuze)](https://github.com/neokuze/ps5-tailscale/releases) | `1.0.0` | neokuze | Sin comprobar | de su repo |
| [ps5-vicefx](https://github.com/windystrife/ps5-vicefx/releases) | `v1.1.1` | windystrife | Sin comprobar | de su repo |
| [ps5-web-browser-fullscreen](https://github.com/owendswang/ps5-web-browser-fullscreen/releases) | `v0.1b` | owendswang | Sin comprobar | del mirror original |
| [ps5-web-file-manager](https://github.com/owendswang/ps5-web-file-manager/releases) | `v1.18` | owendswang | Sin comprobar | del mirror original |
| [ps5_appcache_remove](https://github.com/techsociology/ps5_appcache_remove/releases) | `v1.0.1` | Techsociology | Sin comprobar | dibujo propio |
| [PS5Console](https://github.com/junleb/ps5console/releases) | `6.5.1` | junleb | Sin comprobar | dibujo propio |
| [ps5debug-NG](https://github.com/Pharaoh2k/ps5debug-NG/releases) | `1.3.3` | pharaoh2k | Sin comprobar | del mirror original |
| [PS5Diag](https://github.com/tojala1998/ps5diag/releases) | `v1.0.1` | tojala1998 | Sin comprobar | dibujo propio |
| [PS5Save](https://github.com/heni0xyz/PS5Save/releases) | `v4` | heni0xyz | Sin comprobar | del mirror original |
| [ps5upload](https://github.com/phantomptr/ps5upload/releases) | `v13.1.56` | phantomptr | Sin comprobar | del mirror original |
| [psstats](https://github.com/chongchonghaoman/psstats/releases) | `v0.3.1-rc8` | chongchonghaoman | Sin comprobar | de su repo |
| [PSWloader](https://github.com/mr-Native/PSWloader/releases) | `v1.3.31` | mr-native | Sin comprobar | del mirror original |
| [rdr2-60fps-runtime-patcher](https://github.com/armanate/rdr2-60fps-runtime-patcher/releases) | `v2.0` | armanate | Sin comprobar | dibujo propio |
| [RecompStore](https://github.com/elripalda/recompstore/releases) | `v4.0.0` | elripalda | Sin comprobar | de su repo |
| [ShadowMountPlus](https://github.com/drakmor/ShadowMountPlus/releases) | `1.7beta13a` | drakmor | Sin comprobar | del mirror original |
| [ShadowRipper](https://github.com/muhammad939/shadowripper/releases) | `v1.0.3` | Muhammad939 | Sin comprobar | dibujo propio |
| [shsrv](https://github.com/ps5-payload-dev/shsrv/releases) | `v0.20` | ps5-payload-dev | Sin comprobar | del mirror original |
| [spotless](https://github.com/abhi245y/spotless/releases) | `v0.2.0-beta` | abhi245y | Sin comprobar | de su repo |
| [unrar-ps5](https://github.com/bizkut/unrar-ps5/releases) | `v1.4.0` | bizkut | Sin comprobar | dibujo propio |
| [ViceTuner](https://github.com/hsgod/vicetuner/releases) | `v2.4.1` | HSgod | Sin comprobar | de su repo |
| [WebKit-Autoloader-Installer](https://github.com/itsPLK/ps5-webkit-autoloader/releases) | `v0.9.0` | itsplk | Sin comprobar | del mirror original |
| [websrv](https://github.com/ps5-payload-dev/websrv/releases) | `v0.34` | ps5-payload-dev | Sin comprobar | del mirror original |
| [WelcomeHub](https://github.com/hsgod/welcomehub/releases) | `v2.0.3` | hsgod | Sin comprobar | dibujo propio |
| [WelcomeHubActivator](https://github.com/ghost1372/WelcomeHubActivator/releases) | `v1.3.0` | ghost1372 | Sin comprobar | del mirror original |
| [wfm-7zip-helper](https://github.com/owendswang/wfm-7zip-helper/releases) | `v26.06-1` | owendswang | Sin comprobar | dibujo propio |
| [y2jb-update-blocker](https://github.com/epinorr/y2jb-update-blocker/releases) | `v1.0.2` | epinorr | Sin comprobar | dibujo propio |
| [YetAnotherControllerEnabler](https://github.com/megacadedev/yetanothercontrollerenabler/releases) | `v0.0.1` | megacadedev | Sin comprobar | dibujo propio |
| [ytps5-sponsorblock](https://github.com/mastershivnath007/ytps5-sponsorblock/releases) | `v1.4.0` | MasterShivnath007 | Sin comprobar | de su repo |
| [zftpd](https://github.com/seregonwar/zftpd/releases) | `v1.7.1` | seregonwar | Sin comprobar | del mirror original |
| [zsshd](https://github.com/jinxcase000/zsshd/releases) | `v0.8.1` | jinxcase000 | Sin comprobar | dibujo propio |
<!-- LICENSES_END -->

Si eres autor y quieres que se retire algo, abre una issue.
