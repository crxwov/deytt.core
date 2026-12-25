"""Static checks for the stateful RU Hysteria UDP relay."""

import importlib.util
import socket
import sys
from pathlib import Path


MODULE_PATH = (
    Path(__file__).parents[2] / "server-configs" / "hysteria" / "udp_relay.py"
)
SPEC = importlib.util.spec_from_file_location("hysteria_udp_relay", MODULE_PATH)
udp_relay = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = udp_relay
SPEC.loader.exec_module(udp_relay)


def test_listener_accepts_ipv4_on_dual_stack_socket():
    listener = udp_relay._listener("::", 0)
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sender.sendto(b"probe", ("127.0.0.1", listener.getsockname()[1]))
        listener.settimeout(1)
        assert listener.recvfrom(64)[0] == b"probe"
    finally:
        sender.close()
        listener.close()
