#!/usr/bin/env python3
"""Pre-commit safety guard for the public deytt.core repository.

Blocks forbidden filenames, hardcoded secrets/keys/tokens, real MTProxy ee
secrets, and unexpected public IPv4 literals without printing secret values.
"""

from __future__ import annotations

import ipaddress
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_NAME_PATTERNS = (
    re.compile(r"(^|/)\.env$"),
    re.compile(r"(^|/)\.env\.(?!example$)[^/]+$"),
    re.compile(r"(^|/)secrets\.enc\.yaml$", re.I),
    re.compile(r"(^|/)\.sops\.yaml$", re.I),
    re.compile(r"(^|/)ROADMAP[^/]*\.md$", re.I),
    re.compile(r"(^|/)AGENTS\.md$", re.I),
    re.compile(r"(^|/)(id_rsa|id_ed25519|known_hosts)$", re.I),
    re.compile(r"\.(pem|key|p12|pfx|ppk|sqlite|sqlite3|db|log)$", re.I),
)

CONTENT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key-header", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("github-token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("api-key-sk", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("telegram-bot-token", re.compile(r"(?<!\d)\d{8,10}:[A-Za-z0-9_-]{35}(?!\w)")),
    ("age-secret-key", re.compile("AGE-SECRET-" + "KEY-")),
    ("mtproxy-ee-secret", re.compile(r"\bee(?!1601020304)[0-9a-fA-F]{34,128}\b")),
    ("wireguard-private-key", re.compile(r"^\s*PrivateKey\s*=\s*(?!<|YOUR_|\$|[a-zA-Z]A{30,})[A-Za-z0-9+/]{42,44}={0,2}\s*$", re.M)),
    ("postgres-credential-uri", re.compile(r"postgres(?:ql)?://[^:\s/@]+:(?!<|password\b|PASSWORD\b|\$|\{|\*+)[^@\s{}/]+@(?!db\.internal\b)", re.I)),
)

IPV4_RE = re.compile(r"(?<![\d.])((?:\d{1,3}\.){3}\d{1,3})(?![\d.])")

ALLOWED_PUBLIC_IPS = {
    "1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4",
    "9.9.9.9", "149.112.112.112", "77.88.8.8", "77.88.8.1",
    "100.64.0.0", "120.0.0.0", "131.0.0.0",
    "1.2.3.4", "2.3.4.5", "3.4.5.6",
    "0.0.0.0", "127.0.0.1", "255.255.255.255",
}

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".svg",
    ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".webm",
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".pdf",
}

SKIP_IP_SCAN_PREFIXES = (
    "public-site/assets/",
    "public-site/src/assets/",
)


def _is_allowed_ip(ip_str: str) -> bool:
    if ip_str in ALLOWED_PUBLIC_IPS:
        return True
    try:
        ip = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return True
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_link_local
        or ip.is_unspecified
    ):
        return True
    for net in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "100.64.0.0/10"):
        if ip in ipaddress.IPv4Network(net):
            return True
    return False


def _git_files(scan_all: bool) -> list[str]:
    if scan_all:
        cmd = ["git", "-C", str(ROOT), "ls-files"]
    else:
        cmd = ["git", "-C", str(ROOT), "diff", "--cached", "--name-only", "--diff-filter=ACMR"]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return [line.strip().replace("\\", "/") for line in res.stdout.splitlines() if line.strip()]


def scan(files: list[str]) -> list[str]:
    findings: list[str] = []
    for rel in files:
        for pat in FORBIDDEN_NAME_PATTERNS:
            if pat.search(rel):
                findings.append(f"{rel} — forbidden filename ({pat.pattern})")
                break
        path = ROOT / rel
        if not path.is_file():
            continue
        if path.suffix.lower() in BINARY_EXTENSIONS:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        check_ips = not any(rel.startswith(pref) for pref in SKIP_IP_SCAN_PREFIXES)
        for lineno, line in enumerate(text.splitlines(), 1):
            for rule_name, rule_re in CONTENT_RULES:
                if rule_re.search(line):
                    findings.append(f"{rel}:{lineno} — {rule_name}")
            if check_ips:
                for ip_str in IPV4_RE.findall(line):
                    if not _is_allowed_ip(ip_str):
                        findings.append(f"{rel}:{lineno} — public-ipv4-literal")
    return findings


def main(argv: list[str]) -> int:
    scan_all = "--all" in argv
    files = _git_files(scan_all)
    if not files:
        return 0
    findings = scan(files)
    if findings:
        print("Public safety check FAILED (values redacted):", file=sys.stderr)
        for item in findings:
            print(f"  - {item}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
