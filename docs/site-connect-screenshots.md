# Connect website screenshots

The download page uses captures of native application screens, not recreated
HTML interfaces or generated device renders.

- Windows home and routes: release-built `DeyttConnect.Windows.dll` 0.10.0 from
  `D:/DeyttConnectBuild/windows-polish-0.10.0-20261011/app-publish`.
  The isolated QA capture host renders the actual native controls and the actual
  WebView2 route map. The map capture is composed at its measured native bounds.
  Only the capture fixture changes: Moscow (55.7558, 37.6173) is the demonstration
  origin, with a Netherlands route. Connection is idle; metrics are unmeasured.
  The QA banner is omitted in this separate capture host. Production client
  files and live account/network settings are not edited by the capture host.
- Android settings: direct screen capture of the installed Android application
  on the connected device (installed versionName 0.8.17). It contains stock
  settings labels, no personal account identifiers, coordinates or IP address.
  The system status bar is outside the visible website preview. The full-size
  source contains status icons and time, but no private notification text.
- PNGs are encoded as lossless WebP without modifying the UI pixels. Source
  captures and the temporary capture harness remain at
  `<connect-repo>/.toolchain/site-real-ui/`.
- The published page labels the map location as demonstration data. These
  captures illustrate the interface; they do not establish live VPN behavior.

Public assets are `public-site/assets/connect-*-20261012.webp`. Inspect both
themes and full-size files for account data before replacing any capture.
