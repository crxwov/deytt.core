import pytest

from app._database.migrations import payment_ledger


class _Connection:
    def __init__(self):
        self.statements = []

    async def execute(self, statement):
        self.statements.append(statement)


@pytest.mark.asyncio
async def test_payment_migration_adds_provider_facts_and_unknown_legacy_state():
    connection = _Connection()

    await payment_ledger.apply(connection)

    sql = "\n".join(connection.statements)
    assert "ADD COLUMN IF NOT EXISTS paid_amount NUMERIC(18,2)" in sql
    assert "ADD COLUMN IF NOT EXISTS currency VARCHAR(3)" in sql
    assert "CREATE TABLE IF NOT EXISTS checkout_quotes" in sql
    assert "ADD COLUMN IF NOT EXISTS checkout_quote_id VARCHAR(32)" in sql
    assert "entitlement_status VARCHAR(24) NOT NULL DEFAULT 'unknown'" in sql
    assert "entitlement_issue VARCHAR(48)" in sql
