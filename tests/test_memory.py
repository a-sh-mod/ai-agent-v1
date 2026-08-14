"""Tests for memory.py.

Written before the dead duplicate of list_open_grouped is deleted, deliberately. A test
written after a deletion only proves the deletion did not break what it happens to cover.
Written first, it proves the surviving behaviour existed.

Case 4 is the one that matters. The two definitions of list_open_grouped differ in exactly
one way: the surviving one wraps scheduled_for in COALESCE, so a row with NULL there is
treated as today. The dead one compares NULL directly, and in SQLite NULL < ? and NULL = ?
are both NULL rather than true, so such a row lands in no group at all and disappears from
the grouped view. Only case 4 can tell the two apart.

A NULL scheduled_for is reachable: the column was added by a migration as plain TEXT with
no default, so every row predating that migration has one.

DB_PATH is assigned on the module after import rather than through the environment, because
memory.py reads the environment once at import time and _conn() reads the module global at
call time.
"""

import pathlib
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import memory  # noqa: E402


class MemoryTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._original_db_path = memory.DB_PATH
        memory.DB_PATH = str(pathlib.Path(self._tmp.name) / "test.db")
        memory.init_db()

    def tearDown(self):
        memory.DB_PATH = self._original_db_path
        self._tmp.cleanup()

    def test_add_task_then_list_open(self):
        memory.add_task("write brief")
        rows = memory.list_tasks("open")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "write brief")

    def test_mark_done_removes_from_open(self):
        task_id = memory.add_task("write brief")
        self.assertTrue(memory.mark_done(task_id))
        self.assertEqual(memory.list_tasks("open"), [])

    def test_mark_done_unknown_id_returns_false(self):
        self.assertFalse(memory.mark_done(9999))

    def test_null_scheduled_for_is_grouped_as_today(self):
        """A legacy row with NULL scheduled_for belongs in today, not nowhere.

        This is the case that distinguishes the surviving list_open_grouped from the
        unreachable duplicate. Under the dead version the row appears in none of the three
        groups. add_task cannot produce a NULL, so the row is inserted with raw SQL.
        """
        memory.add_task("normal task")
        with sqlite3.connect(memory.DB_PATH) as conn:
            conn.execute(
                "INSERT INTO tasks (title, notes, status, created_at, scheduled_for) "
                "VALUES (?, '', 'open', ?, NULL)",
                ("legacy row", datetime.now(timezone.utc).isoformat()),
            )

        carry_over, today, future = memory.list_open_grouped()
        titles = {row[1] for row in today}

        self.assertIn("legacy row", titles)
        self.assertIn("normal task", titles)
        self.assertEqual([row[1] for row in carry_over], [])
        self.assertEqual([row[1] for row in future], [])


if __name__ == "__main__":
    unittest.main()
