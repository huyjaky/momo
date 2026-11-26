"""Self-check: the simulated-AWS persistence layer works fully in-process (moto).

No real AWS credentials or network — ``moto`` intercepts boto3 at the botocore
layer. Proves the S3 receipt store round-trips and the DynamoDB ledger mirror
nets to 0 for balanced books.
"""
from moto import mock_aws

from momo_sim.aws.ledger_store import LedgerStore
from momo_sim.aws.receipts import ReceiptStore


def test_receipt_s3_roundtrip():
    receipt = {"user": "u1", "merchant": "mini_shop", "paid": 50_000}
    with ReceiptStore() as store:  # owns its in-process moto S3 mock
        key = store.put_receipt("order-1", receipt)
        assert key == "receipts/order-1.json"
        got = store.get_receipt("order-1")
    assert got == receipt


def test_ledger_dynamodb_nets_to_zero():
    with LedgerStore() as ledger:  # owns its in-process moto DynamoDB mock
        ledger.append_entry("debit:wallet:u1", -50_000)
        ledger.append_entry("credit:order:order-1", 50_000)
        assert ledger.scan_sum() == 0


def test_both_services_under_one_mock():
    # A single in-process AWS mock backs S3 + DynamoDB together — no creds/network.
    with mock_aws():
        receipts = ReceiptStore(manage_mock=False).start()
        ledger = LedgerStore(manage_mock=False).start()
        receipts.put_receipt("order-9", {"paid": 10_000})
        ledger.append_entry("debit:wallet:u2", -10_000)
        ledger.append_entry("credit:order:order-9", 10_000)
        assert receipts.get_receipt("order-9")["paid"] == 10_000
        assert ledger.scan_sum() == 0
