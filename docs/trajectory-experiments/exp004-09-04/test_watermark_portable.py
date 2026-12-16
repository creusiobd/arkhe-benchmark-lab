"""CI portability addendum: run the same frozen contract, close tamper fixture explicitly."""
from contextlib import closing
import sqlite3
import unittest
import test_watermark as frozen

class PortableWatermarkTests(frozen.WatermarkTests):
    def test_tamper_detected(self):
        # Keep the frozen test's setup, mutation and exact expected rejection.
        with frozen.DurableWatermark(self.path) as j:
            j.bootstrap(frozen.inputs(0,0))
        # Connection's context manager commits/rolls back, but does not close it.
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                db.execute("UPDATE journal SET record='{}' WHERE seq=1")
        with self.assertRaisesRegex(frozen.JournalError,"journal_digest"):
            frozen.DurableWatermark(self.path)
        # On Windows, unlink would expose any outstanding SQLite file handle.
        self.path.unlink()
        self.assertFalse(self.path.exists())

if __name__=="__main__":
    unittest.main(verbosity=2)
