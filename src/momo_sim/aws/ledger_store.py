"""DynamoDB-backed mirror of the double-entry ledger, mocked in-process by ``moto``.

Mirrors the same balanced ledger ``momo_sim.state`` keeps in memory: every money
movement is an ``(entry, amount)`` pair, so a healthy book nets to 0. Standalone::

    from momo_sim.aws.ledger_store import LedgerStore
    with LedgerStore() as ledger:
        ledger.append_entry("debit:wallet:u1", -50_000)
        ledger.append_entry("credit:order:order-1", 50_000)
        assert ledger.scan_sum() == 0
"""
from __future__ import annotations

import boto3
from moto import mock_aws


class LedgerStore:
    """Appends ledger entries to a (mocked) DynamoDB table and sums them.

    Owns a :func:`moto.mock_aws` by default (standalone); pass
    ``manage_mock=False`` to use a mock the caller already started.
    """

    def __init__(
        self,
        table: str = "momo-ledger",
        region: str = "us-east-1",
        manage_mock: bool = True,
    ) -> None:
        self.table_name = table
        self.region = region
        self._mock = mock_aws() if manage_mock else None
        self._table = None
        self._seq = 0  # gives each entry a distinct hash key

    def start(self) -> "LedgerStore":
        if self._mock is not None:
            self._mock.start()
        ddb = boto3.resource("dynamodb", region_name=self.region)
        ddb.create_table(
            TableName=self.table_name,
            KeySchema=[{"AttributeName": "entry_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "entry_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        self._table = ddb.Table(self.table_name)
        return self

    def stop(self) -> None:
        if self._mock is not None:
            self._mock.stop()
        self._table = None

    def __enter__(self) -> "LedgerStore":
        return self.start()

    def __exit__(self, *_exc) -> None:
        self.stop()

    def append_entry(self, entry: str, amount: int) -> None:
        self._seq += 1
        self._table.put_item(
            Item={"entry_id": f"{self._seq:08d}", "entry": entry, "amount": amount}
        )

    def scan_sum(self) -> int:
        """Sum every entry's amount (paginating the scan); 0 for a balanced book."""
        total = 0
        kwargs: dict = {}
        while True:
            resp = self._table.scan(**kwargs)
            total += sum(int(item["amount"]) for item in resp["Items"])
            start_key = resp.get("LastEvaluatedKey")
            if not start_key:
                return total
            kwargs["ExclusiveStartKey"] = start_key
