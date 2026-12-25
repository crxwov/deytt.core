#!/usr/bin/env python3
import sys
import os
import re
import time
import subprocess
import threading

C_RESET = '\033[0m'
C_BOLD = '\033[1m'
C_DIM = '\033[2m'
C_CYAN = '\033[36m'
C_GREEN = '\033[32m'
C_YELLOW = '\033[33m'
C_MAGENTA = '\033[35m'
C_RED = '\033[31m'
C_BLUE = '\033[34m'

user_map = {}
client_map = {}
awg_ip_map = {}

def refresh_users():
    global user_map, client_map, awg_ip_map
    try:
        out = subprocess.check_output(
            ["sudo", "-u", "postgres", "psql", "-d", "vpn_db", "-t", "-A", "-F", "\t", "-c",
             "SELECT tg_id, COALESCE(username, ''), COALESCE(first_name, '') FROM tg_users;"],
            text=True
        )
        for line in out.strip().splitlines():
            parts = line.split('\t')
            if len(parts) >= 3:
                tg_id = parts[0].strip()
                uname = parts[1].strip()
                fname = parts[2].strip()
                display = f"@{uname}" if uname else (fname or f"tg:{tg_id}")
                user_map[tg_id] = display

        out_cl = subprocess.check_output(
            ["sudo", "-u", "postgres", "psql", "-d", "vpn_db", "-t", "-A", "-F", "\t", "-c",
             "SELECT id, name, type, COALESCE(ip_address, ''), COALESCE(client_pubkey, ''), tg_id FROM clients;"],
            text=True
        )
        for line in out_cl.strip().splitlines():
            parts = line.split('\t')
            if len(parts) >= 6:
                c_id, c_name, c_type, ip, pub, tg_id = parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]
                client_map[str(c_id)] = (c_name, tg_id)
                if ip:
                    awg_ip_map[ip.split('/')[0]] = (c_name, tg_id)
                if pub:
                    awg_ip_map[pub] = (c_name, tg_id)
    except Exception:
        pass

def get_user_display(tg_id_str):
    if not tg_id_str:
        return 'unknown'
    tg_id_str = str(tg_id_str)
    return user_map.get(tg_id_str, f"tg:{tg_id_str}")

def resolve_hysteria_id(hid):
    if hid == 'external-probe':
        return 'probe', 'probe'
    m = re.match(r'hysteria_user_(-?\d+)', hid)
    if m:
        tg_id = m.group(1)
        return get_user_display(tg_id), tg_id
    m2 = re.match(r'hysteria_(.+)_(\d+)', hid)
    if m2:
        uname, cid = m2.group(1), m2.group(2)
        if cid in client_map:
            cname, tg_id = client_map[cid]
            return get_user_display(tg_id), tg_id
        return f"@{uname}", cid
    return hid, hid

def format_event(ts, proto, proto_color, user, dest, extra=''):
    t_str = f"{C_DIM}[{ts}]{C_RESET}"
    p_str = f"{proto_color}{proto:<10}{C_RESET}"
    u_str = f"{C_BOLD}{C_CYAN}{user:<22}{C_RESET}"
    d_str = f"{C_GREEN}{dest}{C_RESET}"
    e_str = f"{C_DIM}({extra}){C_RESET}" if extra else ""
    return f"{t_str} {p_str} {u_str} -> {d_str} {e_str}"

def poll_awg():
    last_transfer = {}
    while True:
        try:
            out = subprocess.check_output(["awg", "show", "all", "dump"], text=True)
            ts = time.strftime('%H:%M:%S')
            for line in out.strip().splitlines():
                parts = line.split('\t')
                if len(parts) >= 8:
                    iface, pubkey, _, endpoint, allowed_ips, latest_handshake, rx, tx = parts[:8]
                    if latest_handshake == '0':
                        continue
                    age = int(time.time()) - int(latest_handshake)
                    rx_bytes = int(rx)
                    tx_bytes = int(tx)
                    key = (iface, pubkey)
                    prev_rx, prev_tx = last_transfer.get(key, (rx_bytes, tx_bytes))
                    diff = (rx_bytes - prev_rx) + (tx_bytes - prev_tx)
                    last_transfer[key] = (rx_bytes, tx_bytes)
                    if age <= 15 and diff > 1024:
                        ip_clean = allowed_ips.split('/')[0]
                        info = awg_ip_map.get(pubkey) or awg_ip_map.get(ip_clean)
                        user = get_user_display(info[1]) if info else f"peer:{pubkey[:8]}"
                        diff_mb = diff / (1024 * 1024)
                        diff_str = f"+{diff_mb:.2f}MB" if diff_mb >= 0.1 else f"+{diff/1024:.0f}KB"
                        print(format_event(ts, 'AWG', C_YELLOW, user, f"{iface} ({ip_clean})", f"{diff_str}, {age}s ago, {endpoint}"), flush=True)
        except Exception:
            pass
        time.sleep(3)

def main():
    refresh_users()
    threading.Thread(target=poll_awg, daemon=True).start()
    show_probe = '--all' in sys.argv or '-a' in sys.argv

    print(f"{C_BOLD}{C_MAGENTA}=== DEYTT VPN LIVE TRAFFIC MONITOR ==={C_RESET}")
    print(f"{C_DIM}Monitoring Xray (VLESS/Trojan), Hysteria 2, AmneziaWG... (Ctrl+C to stop){C_RESET}")
    if not show_probe:
        print(f"{C_DIM}(Internal probe traffic hidden. Run with --all to show){C_RESET}")
    print("-" * 85, flush=True)

    # Use explicit units to avoid systemd wildcard scanning hang
    cmd = [
        "stdbuf", "-oL", "journalctl",
        "-u", "xray",
        "-u", "hysteria-server@apple_proxy.service",
        "-u", "hysteria-server@auto_pick.service",
        "-u", "hysteria-server@google_proxy.service",
        "-u", "hysteria-server@yandex_proxy.service",
        "-f", "-n", "0", "-o", "cat"
    ]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        bufsize=1
    )

    re_xray = re.compile(r'accepted (?:tcp|udp):(?P<dest>[^ ]+) \[(?P<tag>[^\]]+)\] email: (?P<email>[^@\s]+)')
    re_hy_req = re.compile(r'"id":\s*"(?P<id>[^"]+)".*?"reqAddr":\s*"(?P<dest>[^"]+)"')
    re_hy_conn = re.compile(r'client connected\s+\{"addr":\s*"(?P<addr>[^"]+)",\s*"id":\s*"(?P<id>[^"]+)"')

    for line in proc.stdout:
        ts = time.strftime('%H:%M:%S')
        line = line.strip()

        # 1. Hysteria TCP/UDP request
        m_hy = re_hy_req.search(line)
        if m_hy:
            hid = m_hy.group('id')
            dest = m_hy.group('dest')
            if hid == 'external-probe' and not show_probe:
                continue
            user, tg_id = resolve_hysteria_id(hid)
            m_addr = re.search(r'"addr":\s*"([^"]+)"', line)
            addr = m_addr.group(1) if m_addr else ''
            print(format_event(ts, 'HY2', C_CYAN, user, dest, addr), flush=True)
            continue

        # 2. Hysteria Client Connect
        m_conn = re_hy_conn.search(line)
        if m_conn:
            hid = m_conn.group('id')
            addr = m_conn.group('addr')
            if hid == 'external-probe' and not show_probe:
                continue
            user, tg_id = resolve_hysteria_id(hid)
            print(format_event(ts, 'HY2-AUTH', C_MAGENTA, user, f"CONNECTED from {addr}"), flush=True)
            continue

        # 3. Xray Accepted (VLESS / Trojan / XHTTP)
        m_x = re_xray.search(line)
        if m_x:
            email = m_x.group('email')
            dest = m_x.group('dest')
            tag = m_x.group('tag')
            if (email == 'external-probe' or 'service-ru-de' in email) and not show_probe:
                continue
            m_tg = re.match(r'tg-(-?\d+)', email)
            tg_id = m_tg.group(1) if m_tg else email
            user = get_user_display(tg_id)
            proto = 'TROJAN' if 'trojan' in email else 'VLESS'
            color = C_GREEN if proto == 'VLESS' else C_YELLOW
            print(format_event(ts, proto, color, user, dest, tag), flush=True)
            continue

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nStopped.')
