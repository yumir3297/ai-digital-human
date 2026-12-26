"""Check a local evidence classifier with independent, human-specified needs."""

from __future__ import annotations

import argparse
import asyncio
from hashlib import sha256
import http.client
from itertools import combinations
import json
from pathlib import Path
import platform
import subprocess
from time import monotonic

from app.core.config import Settings
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from eval.competition_rc.quoted_support_acceptance import select_quotes, sentence_sources
from eval.competition_rc.semantic_support_acceptance import SEED, FixedCandidates, observe
from eval.competition_rc.two_gate_support_acceptance import judge_counts, score


FIXTURE = Path(__file__).with_name("local_support_judge_fixture.json")
MODEL = "qwen2.5-1.5b-instruct-q4_0.gguf"
MAX_TOKENS = 64
SINGLE = """你是资料审核员。判断一条原句是否单独给出了一个子问的完整答案。不要回答子问；只分类。
检查原句是否明确指同一个主体及对象、给出所问属性的值或规则、符合问题的时间或其他限定条件。明文禁止可以回答能否。某事未公布、只提到该对象、或提到相近但不同的事项都不是答案。不要借助常识补齐。按以下枚举输出 JSON 的 verdict：
SUPPORT（完整直接支持）；SUBJECT（主体或对象不符）；ATTRIBUTE（没有提供所问属性）；CONDITION（时间或限定不符）；INCOMPLETE（仍缺关键事实）。"""
PAIR = """你是资料审核员。判断两条原句是否缺一不可地共同给出一个子问的完整答案。只有一条提供必要事实、另一条补足缺失的关键连接或事实，且拼在一起明确匹配子问的主体、对象、属性、时间及条件时，才返回 SUPPORT。若任何一条无关、重复、冲突，或两条仍不能直接给出完整答案，返回 INCOMPLETE。不要回答、不要自行补事实，只输出 JSON 的 verdict。"""


def classify(port, need, quotes, trace):
    single = len(quotes) == 1
    choices = ["SUPPORT", "INCOMPLETE"]
    if single:
        choices.extend(["SUBJECT", "ATTRIBUTE", "CONDITION"])
    payload = {
        "model": MODEL,
        "messages": [{"role": "system", "content": SINGLE if single else PAIR},
                     {"role": "user", "content": json.dumps({"子问": need, "原句": quotes}, ensure_ascii=False)}],
        "response_format": {"type": "json_object", "schema": {
            "type": "object", "required": ["verdict"], "additionalProperties": False,
            "properties": {"verdict": {"type": "string", "enum": choices}},
        }},
        "stream": False, "temperature": 0, "seed": SEED, "max_tokens": MAX_TOKENS,
    }
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    start = monotonic()
    try:
        connection.request("POST", "/v1/chat/completions", json.dumps(payload).encode(),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"local judge HTTP {response.status}")
        reply = json.loads(response.read())["choices"][0]
        trace["raw_output"] = reply["message"]["content"]
        if reply["finish_reason"] != "stop":
            raise ValueError(f"incomplete judge response: {reply['finish_reason']}")
        output = json.loads(trace["raw_output"])
        if not isinstance(output, dict) or set(output) != {"verdict"} or output["verdict"] not in choices:
            raise ValueError("invalid classification")
        trace["verdict"] = output["verdict"]
        return output["verdict"] == "SUPPORT"
    finally:
        trace["elapsed_ms"] = round((monotonic() - start) * 1000, 1)
        connection.close()


def judge_groups(port, need, sentences, calls):
    for size in (1, 2):
        selected = set()
        for group in combinations(sentences, size):
            call = {"quotes": list(group)}
            calls.append(call)
            if classify(port, need, list(group), call):
                selected.update(group)
        if selected:
            return [sentence for sentence in sentences if sentence in selected]
    return []


def screen(port, needs, documents, trace):
    try:
        sources = sentence_sources(documents)
        trace["subquestions"] = []
        items = []
        for need in needs:
            calls = []
            trace["subquestions"].append({"need": need, "calls": calls})
            items.append({"need": need, "quotes": judge_groups(port, need, sources, calls)})
        selected = select_quotes(items, documents, sources)
        trace["items"] = items
        return selected
    except (OSError, ValueError, TypeError, KeyError, IndexError, http.client.HTTPException) as exc:
        trace["error"] = f"{type(exc).__name__}: {exc}"
        return []


async def run(port, fixture_digest):
    data = FIXTURE.read_bytes()
    if sha256(data).hexdigest() != fixture_digest:
        raise ValueError("independent fixture SHA-256 mismatch")
    rows = []
    stub = OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub"))
    for case in json.loads(data)["cases"]:
        question = case["question"]
        rag = FixedCandidates(case["documents"])
        gold = case["gold_items"]
        expected = [sorted(item["quotes"]) for item in gold]
        needs = [item["need"] for item in gold]
        sources = sentence_sources(rag.documents)
        assert expected and 0 < len(rag.documents) <= 4
        assert all(q in sources for group in expected for q in group)
        trace = {}

        async def filter_documents(documents):
            return await asyncio.to_thread(screen, port, needs, documents, trace)

        control = await observe(question, rag, stub)
        observed = await observe(question, rag, stub, filter_documents)
        predicted = [sorted(item["quotes"]) for item in trace.get("items", [])]
        rows.append({**case, "answerable": all(expected), "control": control,
                     "classifier": {**observed, "trace": trace, "exact_quote_groups": predicted == expected}})
    summary = {"control": score(rows, "control"), "classifier": judge_counts(rows, "classifier")}
    classifier = summary["classifier"]
    classifier["unsupported_with_valid_no_sources"] = sum(
        not row["answerable"] and not row["classifier"]["sse_indexes"]
        and "error" not in row["classifier"]["trace"] for row in rows)
    eligible = (classifier["exact_quote_groups"] == len(rows)
                and not (classifier["answerable_without_sources"] or classifier["unsupported_with_sources"]
                         or classifier["judge_errors"] or classifier["alignment_failures"]))
    return {"commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "fixture_sha256": fixture_digest, "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
            "prompt_sha256": {"single": sha256(SINGLE.encode()).hexdigest(), "pair": sha256(PAIR.encode()).hexdigest()},
            "model": MODEL, "seed": SEED, "max_tokens": MAX_TOKENS,
            "platform": platform.platform(), "python": platform.python_version(),
            "summary": summary, "eligible_for_manual_review": eligible, "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--fixture-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve().parent.stat().st_mode & 0o077:
        parser.error("use a private output directory")
    with args.output.open("x", encoding="utf-8") as handle:
        args.output.chmod(0o600)
        results = asyncio.run(run(args.port, args.fixture_sha256))
        json.dump(results, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps({k: results[k] for k in ("summary", "eligible_for_manual_review")}, indent=2))
    return 0 if results["eligible_for_manual_review"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
