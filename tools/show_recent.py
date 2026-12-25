#!/usr/bin/env python3
import subprocess
import re
import sys

user_map = {}
try:
    out = subprocess.check_output(
        ['sudo', '-u', 'postgres', 'psql', '-d', 'vpn_db', '-t', '-A', '-F', '\t', '-c',
         "SELECT tg_id, COALESCE(username, ''), COALESCE(first_name, '') FROM tg_users;"],
        text=True
    )
    for line in out.strip().splitlines():
        p = line.split('\t')
        if len(p) >= 3:
            tg_id = p[0].strip()
            uname = p[1].strip()
            fname = p[2].strip()
            user_map[tg_id] = f"@{uname}" if uname else (fname or f"tg:{tg_id}")
except Exception as e:
    sys.stderr.write(f"DB error: {e}\n")

out_logs = subprocess.check_output(
    ['journalctl', '-u', 'xray',
     '-u', 'hysteria-server@apple_proxy.service',
     '-u', 'hysteria-server@auto_pick.service',
     '-u', 'hysteria-server@google_proxy.service',
     '-u', 'hysteria-server@yandex_proxy.service',
     '-n', '300', '--no-pager'],
    text=True
)

re_xray = re.compile(r'(\d{2}:\d{2}:\d{2}).*?accepted (?:tcp|udp):([^ ]+) \[([^\]]+)\] email: (?:tg-)?(-?\d+)(?:-trojan)?@deytt\.invalid')
re_hy = re.compile(r'(\d{2}:\d{2}:\d{2}).*?"addr":\s*"([^"]+)",\s*"id":\s*"([^"]+)",\s*"reqAddr":\s*"([^"]+)"')
re_hy_conn = re.compile(r'(\d{2}:\d{2}:\d{2}).*?client connected\s+\{"addr":\s*"([^"]+)",\s*"id":\s*"([^"]+)"')

results = []
for line in out_logs.splitlines():
    m_x = re_xray.search(line)
    if m_x:
        ts, dest, tag, tg_id = m_x.groups()
        uname = user_map.get(tg_id, f"tg:{tg_id}")
        results.append(f"[{ts}] 🟢 [XRAY/VLESS]  {uname:<20} -> {dest:<35} ({tag})")
        continue

    m_h = re_hy.search(line)
    if m_h:
        ts, addr, hid, dest = m_h.groups()
        if hid == 'external-probe':
            continue
        m_u = re.search(r'hysteria_(?:user_)?([a-zA-Z0-9_]+)', hid)
        uname = f"@{m_u.group(1)}" if m_u else hid
        results.append(f"[{ts}] ⚡ [HYSTERIA 2]  {uname:<20} -> {dest:<35} (from {addr})")
        continue

    m_c = re_hy_conn.search(line)
    if m_c:
        ts, addr, hid = m_c.groups()
        if hid == 'external-probe':
            continue
        m_u = re.search(r'hysteria_(?:user_)?([a-zA-Z0-9_]+)', hid)
        uname = f"@{m_u.group(1)}" if m_u else hid
        results.append(f"[{ts}] 🔑 [HY2 CONNECT] {uname:<20} -> CONNECTED from {addr}")
        continue

for r in results[-45:]:
    print(r)
