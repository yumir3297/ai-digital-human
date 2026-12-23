import importlib.util
import unittest
from datetime import date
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
        self.assertTrue(all("2026-11-25" <= c["created_at"][:10] <= "2026-12-24" for c in chats.values()))

    def test_different_dates_change_records(self):
        self.assertNotEqual(module.build_dataset(date(2026, 12, 24), "light"),
                            module.build_dataset(date(2026, 12, 25), "light"))


if __name__ == "__main__":
    unittest.main()
