from pathlib import Path
from runpy import run_path


extract = run_path(str(Path(__file__).resolve().parents[3] / "scripts" / "extract_competition_data.py"))


def test_spot_answers_use_only_cited_facts_and_preserve_height() -> None:
    record = dict.fromkeys(extract["STRUCTURED_FIELDS"], "")
    record.update(景点名称="灵山大佛", 景区名称="灵山胜境", 具体位置="祥符禅寺北侧。")
    record["建筑/景观参数"] = "佛像高88m，含台基总高101.5m，"
    mentions = {"灵山大佛": ["灵山大佛：重点讲解地理优势", "路线规划：先去梵宫"]}
    entries = extract["build_spot_faqs"]([record], "结构表", mentions)
    assert [entry["category"] for entry in entries] == ["景点介绍", "景点位置", "景点参数"]
    assert entries[0]["answer"] == "灵山大佛位于祥符禅寺北侧。 佛像高88m，含台基总高101.5m，【原始参数疑似不完整】"
    assert entries[2]["answer"].endswith("101.5m，【原始参数疑似不完整】")
    assert entries[0]["sources"] == ["结构表 - 灵山胜境 / 灵山大佛"]


def test_incomplete_measurements_are_flagged_without_guessing_a_unit() -> None:
    parameters = extract["faq_parameters"]
    assert parameters("谷内设有木质步道，总长约1") == "谷内设有木质步道，总长约1【原始参数疑似不完整】"
    assert parameters("步道全长约100米。") == "步道全长约100米。"


def test_visit_time_preserves_full_source_and_late_qualifiers() -> None:
    content = "春秋适宜。" * 60 + "表演时间：10:35（以景区公告为准）"
    sections = [{"title": "最佳游览时间", "content": content}]
    tips, = extract["build_overview_faq"](sections, "指南")
    assert tips["answer"] == content
