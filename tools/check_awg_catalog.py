#!/usr/bin/env python3
"""Read-only AWG catalog preflight; run beside the deployed uebot directory."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
from pathlib import Path
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--bot-dir", type=Path, default=Path(__file__).resolve().parents[1] / "uebot")
args = parser.parse_args()
sys.path.insert(0, str(args.bot_dir.resolve()))

from config import AWG15_SERVERS, AWG31_SERVERS, AWG_PATH  # noqa: E402
from awg_config import awg31_validation_errors, parse_awg_config  # noqa: E402
from handlers._keys import awg  # noqa: E402


async def check_server(server: dict, generation: str) -> list[str]:
    """Check persistence and runtime without returning keys or remote stderr."""
    async def run(*args, **kwargs):
        return await awg.run_cmd(*args, logger=logging.getLogger(__name__), **kwargs)

    errors = []
    remote = awg.is_remote_server(server)
    if remote:
        rc, config_text, _ = await awg._remote_read_file(server, server["conf"], run=run)
        if rc:
            return ["server config unavailable"]
    else:
        path = Path(server["conf"])
        try:
            config_text = path.read_text()
        except OSError:
            return ["server config unavailable"]
        if not os.access(path, os.W_OK) or not os.access(path.parent, os.W_OK):
            errors.append("service user cannot persist/atomically replace config")

    interface = parse_awg_config(config_text)["interface"]
    if interface.get("ListenPort") != str(server["port"]):
        errors.append("configured listen port differs from catalog")
    if generation == "3.1":
        errors.extend(awg31_validation_errors(config_text))
    args = (
        awg.remote_awg_command(server, AWG_PATH, "show", server["interface"], "listen-port")
        if remote else ["sudo", "-n", AWG_PATH, "show", server["interface"], "listen-port"]
    )
    rc, output, _ = await run(*args)
    if rc or output.strip() != str(server["port"]):
        errors.append("runtime interface/port unavailable")
    return errors


async def main() -> int:
    failures = 0
    for generation, servers in (("1.5", AWG15_SERVERS), ("3.1", AWG31_SERVERS)):
        for server in servers:
            try:
                errors = await check_server(server, generation)
            except Exception as exc:
                # Configuration and SSH exceptions may contain private addresses.
                errors = [type(exc).__name__]
            failures += bool(errors)
            print(f"AWG {generation} {server['id']}: " + ("; ".join(errors) if errors else "PASS"))
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
