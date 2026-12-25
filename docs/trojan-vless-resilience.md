# Trojan / VLESS TCP resilience

The published transports use TLS WebSocket. Keep credentials, SNI, paths, exit
countries and RU+DE chaining intact; a TLS fingerprint change does not repair
certificate identity or network reachability.

## TCP host profile

`server-configs/security/90-deytt-tcp.conf` enables BBR for new TCP sockets and
MTU probing only after a detected black hole (`tcp_mtu_probing=1`). It does not
change firewall rules, interface MTU, routes, live qdiscs or socket buffers.
Docker edges use host networking, so apply on the host, not inside containers.

Deploy from a checkout of GitHub `main`, one published host at a time:

1. Save `sysctl -n net.ipv4.tcp_congestion_control` and
   `sysctl -n net.ipv4.tcp_mtu_probing`, and preserve any existing target files.
2. `modprobe tcp_bbr`; require `bbr` in `tcp_available_congestion_control`.
3. Install the module list as `/etc/modules-load.d/deytt-bbr.conf` and the profile
   as `/etc/sysctl.d/90-deytt-tcp.conf`, owned by root with mode 0644.
4. Apply **only** `sysctl -p /etc/sysctl.d/90-deytt-tcp.conf`; verify effective
   values. Do not reload unrelated sysctls or restart VPN/SSH/network services.
5. Prove fresh authenticated tunnels, HTTPS and bounded throughput per protocol.
   On failure, restore the saved values and original files before continuing.

NL/DE/RU already used BBR on 2026-10-15; FI/IT used CUBIC. A bounded FI/IT
8 MB HTTPS comparison from NL improved after a BBR trial. Measurements from NL
cannot establish mobile-operator behavior or guaranteed throughput.

## Shared auto-pick certificate

`server-configs/hysteria/deploy-auto-pick-certificate.sh` is a **global** Certbot
deploy hook. It must ignore unrelated lineages before installing files or
restarting services. The expected lineage is
`/etc/letsencrypt/live/auto.deytt.space`; hostname, remaining lifetime and the
certificate/key pair must pass before installation and edge distribution.

On 2026-10-15 an unrelated renewal overwrote both shared auto-pick certificates.
Both DNS addresses failed verified TLS while individual regional profiles
worked. Restore from the intended lineage through the corrected hook and verify
each DNS address independently with certificate verification enabled.

Run `python3 tools/test_auto_pick_certificate_hook.py` on Linux (standard library
and OpenSSL only; it also supports pytest discovery).
Tests execute the actual shell hook with disposable certificates and service
stubs; no production paths are modified.

Kernel parameter semantics:
https://www.kernel.org/doc/html/latest/networking/ip-sysctl.html
