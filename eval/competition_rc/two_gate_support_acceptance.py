"""Test isolated question coverage and per-item evidence before source events."""

from __future__ import annotations

import argparse
import asyncio
from hashlib import sha256
import http.client
import json
from pathlib import Path
import platform
import subprocess
from time import monotonic

from app.core.config import Settings
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from eval.competition_rc.quoted_support_acceptance import select_quotes, sentence_sources
from eval.competition_rc.semantic_support_acceptance import MODEL, SEED, FixedCandidates, observe


FIXTURE = Path(__file__).with_name("two_gate_support_fixture.json")
MAX_TOKENS = 256
SPLIT = """只从游客原问提取须回答的子问，不回答，不看资料。按问句顺序列出所有子问，每条写成完整问句，补全省略的共同主体和限定词，保留日期、对象和条件。一个句子并列请求两个不同事实也必须分别列出。单一问题只列一条。输出 JSON 对象 {"needs":["完整子问"]}。"""
COVER = """核对给出的子问列表能否完整代替游客原问。逐一检查是否遗漏问项，是否换了属性、主体、对象、时间或条件，是否擅自加入新要求。没有资料可查，只比较两个输入。只有列表回答完就准确完整回答原问时返回 {"complete":true}，否则返回 {"complete":false}。"""
SUPPORT = """仅检查一个子问的资料支持。列出能直接回答这个子问的全部且仅有的必要公示原句。先核对同一主体与对象，再核对确切属性，再核对时间、状态等条件。相近主体、别的服务、不同条件、候选提案、只说明部分事实均不算。明文禁止能回答“能否”。若需要两句才能得到答案，两句都选；若缺少任何一环，选空数组。不要生成答案，不借助常识。只输出 JSON 对象 {"quotes":[]} 或把原句逐字填入 quotes。"""


def schema(key, value):
    return {"type": "object", "required": [key], "additionalProperties": False,
            "properties": {key: value}}


def ask(port, instructions, inputs, key, value_schema, trace):
    body = {
        "model": MODEL,
        "messages": [{"role": "system", "content": instructions},
                     {"role": "user", "content": json.dumps(inputs, ensure_ascii=False)}],
        "response_format": {"type": "json_object", "schema": schema(key, value_schema)},
        "stream": False, "temperature": 0, "seed": SEED, "max_tokens": MAX_TOKENS,
    }
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    start = monotonic()
    try:
        connection.request("POST", "/v1/chat/completions", json.dumps(body).encode(),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"local judge HTTP {response.status}")
        reply = json.loads(response.read())["choices"][0]
        trace["raw_output"] = reply["message"]["content"]
        if reply["finish_reason"] != "stop":
            raise ValueError(f"incomplete judge response: {reply['finish_reason']}")
        parsed = json.loads(trace["raw_output"])
        if not isinstance(parsed, dict) or set(parsed) != {key}:
            raise ValueError(f"invalid result for {key}")
        return parsed[key]
    finally:
        trace["elapsed_ms"] = round((monotonic() - start) * 1000, 1)
        connection.close()


def judge_quotes(port, needs, documents, trace):
    sources = sentence_sources(documents)
    items = []
    trace["support_calls"] = []
    for need in needs:
        call = {"need": need}
        trace["support_calls"].append(call)
        quotes = ask(port, SUPPORT, {"子问": need, "候选原句": list(sources)}, "quotes",
                     {"type": "array", "items": {"type": "string", "enum": list(sources)}}, call)
        items.append({"need": need, "quotes": quotes})
    selected = select_quotes(items, documents, sources)
    trace["items"] = items
    return selected


def screen(port, question, documents, trace, *, diagnostic_needs=None):
    try:
        needs = diagnostic_needs
        if needs is None:
            trace["split"] = {}
            needs = ask(port, SPLIT, {"游客问题": question}, "needs",
                        {"type": "array", "minItems": 1, "items": {"type": "string"}}, trace["split"])
            if not isinstance(needs, list) or not needs or any(not isinstance(n, str) or not n.strip() for n in needs):
                raise ValueError("invalid subquestions")
            needs = [need.strip() for need in needs]
            if len(needs) != len(set(needs)):
                raise ValueError("repeated subquestions")
            trace["needs"] = needs
            trace["coverage"] = {}
            complete = ask(port, COVER, {"游客原问": question, "待核对子问": needs}, "complete",
                           {"type": "boolean"}, trace["coverage"])
            if type(complete) is not bool:
                raise ValueError("invalid coverage verdict")
            trace["coverage"]["complete"] = complete
            if not complete:
                return []
        return judge_quotes(port, needs, documents, trace)
    except (OSError, ValueError, TypeError, KeyError, IndexError, http.client.HTTPException) as exc:
        trace["error"] = f"{type(exc).__name__}: {exc}"
        return []


def score(rows, arm):
    positives = [row for row in rows if row["answerable"]]
    negatives = [row for row in rows if not row["answerable"]]
    return {
        "answerable": len(positives), "unsupported": len(negatives),
        "answerable_without_sources": sum(not r[arm]["sse_indexes"] for r in positives),
        "unsupported_with_sources": sum(bool(r[arm]["sse_indexes"]) for r in negatives),
        "unsupported_with_stub_calls": sum(r[arm]["generation_calls"] for r in negatives),
        "unsupported_with_stub_citations": sum(bool(r[arm]["final_citation_indexes"]) for r in negatives),
        "alignment_failures": sum(not r[arm]["aligned"] for r in rows),
    }


def judge_counts(rows, arm):
    counts = score(rows, arm)
    counts.update(
        judge_errors=sum("error" in r[arm]["trace"] for r in rows),
        exact_quote_groups=sum(r[arm]["exact_quote_groups"] for r in rows),
        answerable_exact_quote_groups=sum(r[arm]["exact_quote_groups"] for r in rows if r["answerable"]),
        unsupported_exact_quote_groups=sum(r[arm]["exact_quote_groups"] for r in rows if not r["answerable"]),
    )
    return counts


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
        assert expected and 0 < len(rag.documents) <= 5
        assert all(q in sentence_sources(rag.documents) for group in expected for q in group)
        row = {**case, "answerable": all(expected), "control": await observe(question, rag, stub)}
        for arm, diagnostic_needs in (("two_gate", None), ("gold_split_diagnostic", [item["need"] for item in gold])):
            trace = {}

            async def filter_documents(documents):
                return await asyncio.to_thread(screen, port, question, documents, trace,
                                               diagnostic_needs=diagnostic_needs)

            observed = await observe(question, rag, stub, filter_documents)
            predicted = [sorted(item["quotes"]) for item in trace.get("items", [])]
            row[arm] = {**observed, "trace": trace, "exact_quote_groups": predicted == expected}
        rows.append(row)
    summary = {"control": score(rows, "control"), "two_gate": judge_counts(rows, "two_gate"),
               "gold_split_diagnostic": judge_counts(rows, "gold_split_diagnostic")}
    main = summary["two_gate"]
    eligible = (main["exact_quote_groups"] == len(rows)
                and not (main["answerable_without_sources"] or main["unsupported_with_sources"]
                         or main["judge_errors"] or main["alignment_failures"]))
    return {"commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "fixture_sha256": fixture_digest, "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
            "prompt_sha256": {key: sha256(value.encode()).hexdigest() for key, value in
                              (("split", SPLIT), ("coverage", COVER), ("support", SUPPORT))},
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
