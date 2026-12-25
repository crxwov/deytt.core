# AmneziaWG configuration

`awg.conf.example` documents the required server fields. Render a live
`awg0.conf` (AWG 1.5) or `awg3.conf` (AWG 3.1) outside Git and install it with
restricted permissions.

Live peer blocks contain customer public keys and assigned addresses. They are
runtime state, not infrastructure templates, and must never be committed.
