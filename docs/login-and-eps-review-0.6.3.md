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

### Interactive account steps

The Installer and Enduser V3.15.0 `LoginActivity` callbacks handle
pre-inspection flag `f=1` with a prompt to modify the password and `f=2`
by opening the required email change. Home Assistant surfaces the app step
as a setup or reconfiguration error and, for an existing entry that fails to
load, in Repairs. The integration stops before sending the password proof
when a flag requires interaction or has an invalid or unknown value. Only
the two documented action flags produce an app-action repair.

## Enduser grid status and EPS

The second screenshot in [discussion #89](https://github.com/Phil-0805/hoymiles-home-assistant/discussions/89)
matches the S-Miles Cloud storage inverter table. It shows the inverter
operating in grid-connected mode while the EPS phases already have voltage.
EPS voltage alone therefore cannot show that backup power has taken over.
Inverter operating mode, grid availability and power supplied to backup loads
are separate measurements.

The public web client defines that table in `INVERTER_TABS`, group 6. The
operating status is `inv_state`. `veps_a`, `veps_b` and `veps_c` display
EPS phase voltages independently. The device view in `index-Cj3eq09Y.js`
reads the table with `getRealTimeIndicators` and renders each row's
`fmt_val`, with `val` as a fallback. It records `last_data_time`.
The request is a POST to `/pvm-data/api/0/indicators/data/select_real_indicators_data`
with station `sid`, group `type: 6` and an `inv_list` containing the
selected inverter's `id`, `sn` and device `type`. For this beta the
integration uses only the single type-6 inverter case.

The Enduser V3.15.0 archive independently registers the same route as
`PVM-DATA_DATA_SELECT_REAL_INDICATORS_DATA`. For the ES indicators view,
`EsRealDataListActivity` calls `HttpHelper.M1` with `sid`, group type and
the selected inverter list. `EEsIndicatorsType.TYPE_INVERTER_ES` assigns
group 6. `EsRealdataListBean` models `last_data_time` and rows with `key`,
`fmt_val` and `val`. The SHA-256 of the APK's
`assets/domain/online_domain.json` is
`e16d2641adf71080a378df19a63f29abe1bb641ad8963fb82803d196ef97c873`.
The separate Android `LdRealtimeDianwangFragment` reads local device protobuf
fields. Its meter status is a different signal.

### Trying the beta sensor

Enable **Read storage inverter operating status (experimental)** in the
Enduser plant options. The integration checks the validated Enduser tree at
most hourly and reads the operating mode at most once per minute when one
eligible target is known. Regular station monitoring has its own update path.
The sensor recognizes the displayed labels **On-grid Mode**, the German
label shown in the discussion, **Off-grid Mode** and **Bypass Mode**.
It accepts those labels only from `inv_state`. Numeric state codes remain
unmapped. The sensor requires a source timestamp no older than three minutes.
An offset in the timestamp takes precedence. For a timestamp without an offset
the beta uses the configured plant timezone and rejects ambiguous clock times.

Compare **Storage inverter operating status** with the inverter table
during normal operation. If the plant naturally enters island operation,
a Home Assistant state trigger to `off_grid` can report that the inverter
entered that mode. Such a notification establishes the inverter's reported
mode. Verification of a utility outage or EPS actively carrying a load
still requires other evidence. Cloud response timing and account permissions
remain untested on the discussion reporter's installation. Diagnostics show
the feature status and a recognized mode without serials or raw response text.
