# Hoymiles login and Enduser EPS review for v0.6.3

## Sources

Reviewed on 2026-12-27. The Android packages came from the APKPure listings
for [Home](https://apkpure.net/s-miles-balcony/com.hm.balcony),
[Installer](https://apkpure.net/s-miles-installer/com.hm.hemaiInstall1) and
[Enduser](https://apkpure.net/s-miles-enduser/com.hm.hemaiClient1).
The XAPK manifests and Android base APK badging agreed on package and version.
The base APK signatures verify locally. Publisher authenticity was not
independently established for the mirror downloads. The apps were inspected
statically and were never installed or run.

| Package | Version and code | XAPK SHA-256 | Base APK SHA-256 |
| --- | --- | --- | --- |
| `com.hm.balcony` | V3.0.2 / 2026121600 | `28b1f3d740af441a81ae32a910b1c601bd464099a3180eba21753ab0bacfc641` | `3b654fe0ebd95578ac43699f6c4a7b791f43c798b7820421ca97ffb8be82bbf4` |
| `com.hm.hemaiInstall1` | V3.15.0 / 2026121520 | `42d4def16c7f6ffed2875116e6315eb506fe964950a24ad2a1bfa20dc4ae152a` | `c6a4612921d9225e078e62b8ad13c19bbbbbc9486d3f38f0c5420c7047e8ac36` |
| `com.hm.hemaiClient1` | V3.15.0 / 2026121520 | `30c2e5c26a85646b4cee4f4123aaf70ab96985796f1c3b11419e77de2aeba12a` | `083ecdf2669b3c13de4730f39b729daf6c1bc02176d3dcac653bfbc9b5365252` |

The unauthenticated [manufacturer web entry](https://global.hoymiles.com/website/)
loaded [index-DobEC0WG.js](https://static.hoymiles.com/cdncache/website/js/index-DobEC0WG.js),
SHA-256 `609a0e8f81d7a83c3b4a52739f44832e081467da8b005bd498a6ba52ebcbca51`.
The device views reviewed were
[plantDeviceDetail-B6532qlU.js](https://static.hoymiles.com/cdncache/website/js/plantDeviceDetail-B6532qlU.js)
(`3ee9045b17eb1f0944f7f0571b0d300feba28b169b0434c90678ac3800015c86`)
and [index-Cj3eq09Y.js](https://static.hoymiles.com/cdncache/website/js/index-Cj3eq09Y.js)
(`29dba162727c3b4cf98d8889c1d73743b848b77f0bf339036dacb6237f99f9f8`).
No authenticated requests were made.

## Login

Home's normal `LoginActivity` requests the challenge through
`Auth3PreManager.g`. It builds the login in `Auth3PreManager.e`, which
selects Argon2id for v3 and still calls the legacy password helper for
other challenge versions. Installer and Enduser still dispatch
`LoginActivity` password authentication on v1, v2 and v3. In both packages
`StringUtilsDawn.b0` is the v1 MD5 helper, `e0` delegates to the combined
legacy helper for v2, and `d0` uses Argon2id for v3. The web client's
`useLogin` also retains its v1/v2 and v3 paths.

Static inspection establishes that the paths remain in current clients.
It cannot establish how many accounts the server still assigns to each
version. The integration keeps its existing explicit server challenge
selection and regional HTTPS checks. CodeQL's finding reflects real legacy
password handling and should remain visible while supported.

## Enduser grid status and EPS

The [discussion #89](https://github.com/Phil-0805/hoymiles-home-assistant/discussions/89)
reporter confirmed that the first plant status they inspected does not
reflect EPS. Enduser V3.15.0 has a separate local equipment view,
`LdRealtimeDianwangFragment`, which prints `grid.smConnectStatus` and
per-phase voltages from `LdRealDataEsModel`. The app populates that model in
`ClientTest` from the local device protobuf stream. The inspected public
web inverter-detail path reads device details
but did not establish the reported app field or its semantics for Enduser.

There is still no confirmed Enduser cloud field for a grid outage or active
EPS supply. A report showing the exact inverter-detail label and value during
normal operation and a naturally occurring outage would help identify the
correct signal. Zero grid power alone is insufficient to identify either state.
