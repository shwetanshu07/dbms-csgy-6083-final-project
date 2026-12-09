import datetime
import json
from decimal import Decimal

from django.test import TestCase, TransactionTestCase

from .audit import entity_key, write_audit
from .db import fetch_one


class AuditTests(TestCase):
    def test_entity_key_format(self):
        self.assertEqual(entity_key(trip=101, group=3), "trip=101;group=3")
        with self.assertRaises(ValueError):
            entity_key(trip="101;group=9")

    def test_write_audit_stores_safe_json(self):
        audit_id = write_audit(
            actor_id=None,
            action_type="PAYMENT_RECORDED",
            entity_type="TRIP_GROUP",
            entity_key=entity_key(trip=101, group=1),
            old={"paid": Decimal("300.00")},
            new={
                "paid": Decimal("500.00"),
                "at": datetime.datetime(2027, 1, 8, 16, 0),
                "password": "never-stored",
                "nested": {"card_number": "4111", "method": "DEBIT_CARD"},
            },
        )
        row = fetch_one("SELECT * FROM GSC_AUDIT_LOG WHERE AUDIT_ID = %s", [audit_id])
        new = json.loads(row["NEW_VALUES"])
        self.assertEqual(new["paid"], "500.00")
        self.assertEqual(new["at"], "2027-01-08T16:00:00")
        self.assertNotIn("password", new)
        self.assertEqual(new["nested"], {"method": "DEBIT_CARD"})
        self.assertEqual(json.loads(row["OLD_VALUES"]), {"paid": "300.00"})
        self.assertIsNone(row["ACTOR_USER_ID"])
        self.assertEqual(row["ENTITY_KEY"], "trip=101;group=1")


class AuditOutsideTransactionTests(TransactionTestCase):
    def test_write_audit_requires_the_callers_transaction(self):
        with self.assertRaises(RuntimeError):
            write_audit(
                actor_id=None, action_type="X", entity_type="Y", entity_key="k=1", new={}
            )
