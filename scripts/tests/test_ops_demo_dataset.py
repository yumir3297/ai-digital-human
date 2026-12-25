import importlib.util
import unittest
from datetime import date, datetime, timedelta, timezone
from collections import Counter, defaultdict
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
        self.assertGreater(len({t.time() for t in local_times if t.date() == day}), 2)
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

    def test_quality_across_seed_dates_and_scales(self):
        seeds = (date(2024, 3, 1), date(2026, 1, 14), date(2026, 12, 24), date(2026, 12, 27))
        for scale, expected in (("light", (40, 200, 20, 10, 6)), ("full", (4000, 20000, 2000, 1000, 80))):
            for day in seeds:
                with self.subTest(scale=scale, seed=day):
                    data = module.build_dataset(day, scale)
                    self.assertEqual(data, module.build_dataset(day, scale))
                    chats = data["chats"]
                    by_session, by_query = defaultdict(list), defaultdict(list)
                    for chat in chats:
                        by_session[chat["session_id"]].append(chat)
                        by_query[chat["normalized_query"]].append(chat)
                    self.assertEqual((len(by_session), len(chats), len(data["visitors"]), len(data["feedback"]),
                                      len(data["blind_spots"])), expected)
                    self.assertEqual([c["created_at"] for c in chats], sorted(c["created_at"] for c in chats))
                    self.assertEqual([c["id"] for c in chats], list(range(1, len(chats) + 1)))
                    self.assertGreaterEqual(len({c["normalized_query"] for c in chats if c["sources"]}), 55 if scale == "full" else 36)
                    self.assertEqual({c["input_mode"] for c in chats}, {"text", "voice"})
                    self.assertGreaterEqual(len({c["response_strategy"] for c in chats}), 4)
                    self.assertGreaterEqual(len({s["title"] for c in chats for s in c["sources"]}), 10)
                    self.assertTrue(any(c["emotion_conflict"] for c in chats))
                    self.assertTrue(any(c["input_mode"] == "voice" and c["audio_emotion"] is None for c in chats))
                    self.assertTrue(any(c["fused_emotion"] != "neutral" and c["response_strategy"] == "neutral" for c in chats))
                    self.assertTrue(any(c["response_strategy"] == "clarify" and c["fused_emotion"] == "neutral" for c in chats))
                    self.assertTrue(all(c["input_mode"] == "voice" for c in chats if c["audio_emotion"] is not None))
                    self.assertTrue(all(s["synthetic"] and s["snippet"] in c["answer"]
                                        for c in chats for s in c["sources"]))
                    local = {c["id"]: datetime.fromisoformat(c["created_at"]).replace(tzinfo=timezone.utc)
                             .astimezone(module.SHANGHAI) for c in chats}
                    self.assertEqual({t.date() for t in local.values()}, {day - timedelta(days=i) for i in range(30)})
                    self.assertGreater(len({len(group) for group in by_session.values()}), 1)
                    for group in by_session.values():
                        start, end = local[group[0]["id"]], local[group[-1]["id"]]
                        self.assertEqual(start.date(), end.date())
                        self.assertLess(end - start, timedelta(minutes=40))
                        self.assertLess(start, end)
                        self.assertEqual(len({c["raw_query"] for c in group}), len(group))
                    for profile in data["visitors"]:
                        group = by_session[profile["session_id"]]
                        self.assertEqual(profile["last_seen_at"], group[-1]["created_at"])
                        self.assertTrue(profile["preference_tags"])
                        self.assertEqual(group[0]["sources"][0]["title"].split(" · ")[1],
                                         group[-1]["sources"][0]["title"].split(" · ")[1])
                    self.assert_feedback(data, chats, day)
                    self.assert_blind_spots(data, by_query)

    def test_same_day_cutoff_supports_morning_and_preopening(self):
        day = date(2026, 12, 24)
        for hour in (0, 8, 10, 13, 18):
            for scale in ("light", "full"):
                with self.subTest(hour=hour, scale=scale):
                    cutoff = datetime.combine(day, datetime.min.time()) + timedelta(hours=hour)
                    data = module.build_dataset(day, scale, cutoff=cutoff)
                    self.assertEqual(data, module.build_dataset(day, scale, cutoff=cutoff))
                    boundary = module.utc_text(cutoff)
                    midnight = module.utc_text(datetime.combine(day, datetime.min.time()))
                    self.assertTrue(all(row["created_at"] <= boundary for key in ("chats", "feedback") for row in data[key]))
                    self.assertEqual(any(row["created_at"] >= midnight for row in data["feedback"]), hour >= 10)

    def assert_feedback(self, data, chats, day):
        ratings = data["feedback"]
        by_id = {chat["id"]: chat for chat in chats}
        self.assertEqual(len({r["chat_log_id"] for r in ratings}), len(ratings))
        self.assertEqual({r["rating"] for r in ratings}, {"positive", "negative"})
        self.assertEqual({by_id[r["chat_log_id"]]["hit_level"] for r in ratings}, set(module.LATENCY))
        midnight = module.utc_text(datetime.combine(day, datetime.min.time()))
        week_start = module.utc_text(datetime.combine(day - timedelta(days=6), datetime.min.time()))
        self.assertTrue(any(by_id[r["chat_log_id"]]["created_at"] >= midnight for r in ratings))
        self.assertGreaterEqual(sum(by_id[r["chat_log_id"]]["created_at"] >= week_start for r in ratings), 3)
        for rating in ratings:
            chat = by_id[rating["chat_log_id"]]
            self.assertEqual(rating["session_id"], chat["session_id"])
            self.assertTrue(rating["is_demo"] and rating["comment"])
            self.assertEqual(rating["reason_code"] is not None, rating["rating"] == "negative")
            self.assertLess(chat["created_at"], rating["created_at"])
            self.assertLess(rating["created_at"], module.utc_text(datetime.combine(day + timedelta(days=1), datetime.min.time())))

    def assert_blind_spots(self, data, by_query):
        faqs = {f["id"]: f for f in data["faqs"]}
        self.assertEqual({s["status"] for s in data["blind_spots"]}, {"open", "resolved"})
        self.assertGreater(len({s["hit_count"] for s in data["blind_spots"]}), 3)
        for spot in data["blind_spots"]:
            logs = by_query[spot["normalized_query"]]
            misses = [c for c in logs if c["hit_level"] == "rag_insufficient"]
            self.assertEqual(spot["hit_count"], len(misses))
            self.assertEqual(spot["first_seen_at"], misses[0]["created_at"])
            self.assertEqual(spot["last_seen_at"], misses[-1]["created_at"])
            self.assertEqual(set(spot["raw_query_samples"]), {c["raw_query"] for c in misses})
            self.assertTrue(all(not c["sources"] for c in misses))
            if spot["status"] == "open":
                self.assertEqual(len(logs), len(misses))
                self.assertIsNone(spot["resolved_at"])
                self.assertIsNone(spot["resolved_faq_id"])
            else:
                faq = faqs[spot["resolved_faq_id"]]
                self.assertEqual(spot["resolution_type"], "faq")
                self.assertEqual(spot["resolved_at"], faq["created_at"])
                self.assertLess(spot["last_seen_at"], spot["resolved_at"])
                self.assertEqual(set(faq["aliases"]), set(spot["raw_query_samples"]) |
                                 {module.normalized_question(raw) for raw in spot["raw_query_samples"]})
                hits = [c for c in logs if c["hit_level"] == "faq_exact"]
                self.assertEqual({c["raw_query"] for c in hits}, set(spot["raw_query_samples"]))
                for hit in hits:
                    self.assertGreater(hit["created_at"], spot["resolved_at"])
                    self.assertEqual(hit["answer"], faq["answer"])
                    self.assertEqual([source["title"] for source in hit["sources"]], faq["sources"])


if __name__ == "__main__":
    unittest.main()
