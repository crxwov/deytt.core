from agent import GATE, MAX_UPLOAD_WORKERS


def test_upload_gate_allows_advertised_concurrency_per_client():
    client = "203.0.113.10"
    acquired = [GATE.acquire(client, "upload") for _ in range(MAX_UPLOAD_WORKERS)]
    try:
        assert all(acquired)
        assert not GATE.acquire(client, "upload")
        assert GATE.acquire("203.0.113.11", "upload")
    finally:
        for _ in acquired:
            GATE.release(client, "upload")
        GATE.release("203.0.113.11", "upload")
