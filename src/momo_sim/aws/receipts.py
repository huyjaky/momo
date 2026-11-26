"""S3-backed receipt store, mocked in-process by ``moto`` (no real AWS).

Standalone demo (spins up its own fake S3, writes + reads a receipt, no cloud)::

    from momo_sim.aws.receipts import ReceiptStore
    with ReceiptStore() as store:
        key = store.put_receipt("order-1", {"user": "u1", "paid": 50_000})
        print(store.get_receipt("order-1"))
"""
from __future__ import annotations

import json

import boto3
from moto import mock_aws


class ReceiptStore:
    """Writes/reads order receipts as JSON objects in a (mocked) S3 bucket.

    Owns a :func:`moto.mock_aws` by default so it runs standalone; pass
    ``manage_mock=False`` to provision the bucket under a mock the caller has
    already started (e.g. a single ``with mock_aws():`` wrapping several stores).
    """

    def __init__(
        self,
        bucket: str = "momo-receipts",
        region: str = "us-east-1",
        manage_mock: bool = True,
    ) -> None:
        self.bucket = bucket
        self.region = region
        self._mock = mock_aws() if manage_mock else None
        self._s3 = None

    def start(self) -> "ReceiptStore":
        if self._mock is not None:
            self._mock.start()
        self._s3 = boto3.client("s3", region_name=self.region)
        # us-east-1 is the one region that must NOT carry a LocationConstraint.
        self._s3.create_bucket(Bucket=self.bucket)
        return self

    def stop(self) -> None:
        if self._mock is not None:
            self._mock.stop()
        self._s3 = None

    def __enter__(self) -> "ReceiptStore":
        return self.start()

    def __exit__(self, *_exc) -> None:
        self.stop()

    @staticmethod
    def _key(order_id: str) -> str:
        return f"receipts/{order_id}.json"

    def put_receipt(self, order_id: str, data: dict) -> str:
        """Write *data* as a JSON receipt; return the S3 key it landed at."""
        key = self._key(order_id)
        self._s3.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=json.dumps(data).encode("utf-8"),
            ContentType="application/json",
        )
        return key

    def get_receipt(self, order_id: str) -> dict:
        obj = self._s3.get_object(Bucket=self.bucket, Key=self._key(order_id))
        return json.loads(obj["Body"].read())
