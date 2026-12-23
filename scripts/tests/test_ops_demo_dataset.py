import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone
from collections import Counter
from pathlib import Path


spec = importlib.util.spec_from_file_location(
    "ops_demo_dataset", Path(__file__).resolve().parents[1] / "ops_demo_dataset.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class OpsDemoDatasetTests(unittest.TestCase):
    def test_light_is_repeatable_and_linked(self):
        day = date(2026, 12, 24)
        data = module.build_dataset(day, "light")
        self.assertEqual(data, module.build_dataset(day, "light"))
        self.assertEqual(len(data["chats"]), 200)
        self.assertIsNone(data["previous_period"])
        chats = {c["id"]: c for c in data["chats"]}
        for rating in data["feedback"]:
            self.assertTrue(rating["is_demo"])
            self.assertEqual(rating["session_id"], chats[rating["chat_log_id"]]["session_id"])
        self.assertTrue(all(c["session_id"].startswith("ops-demo:") for c in chats.values()))
        local_times = [datetime.fromisoformat(c["created_at"]).replace(tzinfo=timezone.utc).astimezone(module.SHANGHAI) for c in chats.values()]
        self.assertTrue(all(date(2026, 11, 25) <= t.date() <= day for t in local_times))
        self.assertTrue(all(t.time() == datetime.min.time() for t in local_times if t.date() == day))
        self.assertTrue(all("T" not in c["created_at"] and len(c["created_at"]) == 26 for c in chats.values()))
        counts = Counter(c["normalized_query"] for c in chats.values() if c["hit_level"] == "rag_insufficient")
        for blind in data["blind_spots"]:
            self.assertEqual(blind["hit_count"], counts[blind["normalized_query"]])
            self.assertGreater(blind["hit_count"], 0)
        self.assertTrue(all(c["sources"] for c in chats.values() if c["hit_level"] != "rag_insufficient"))
        self.assertTrue(all(r["reason_code"] for r in data["feedback"] if r["rating"] == "negative"))
        self.assertNotIn("佛光广场夜间灯会", str(data))

    def test_different_dates_change_records(self):
        self.assertNotEqual(module.build_dataset(date(2026, 12, 24), "light"),
                            module.build_dataset(date(2026, 12, 25), "light"))


if __name__ == "__main__":
    unittest.main()
