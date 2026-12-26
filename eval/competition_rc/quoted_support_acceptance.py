"""Probe itemized verbatim evidence at the production pre-SSE boundary."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import replace
from hashlib import sha256
import http.client
import json
from pathlib import Path
import platform
import re
import subprocess
from time import monotonic

from app.core.config import Settings
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from eval.competition_rc.semantic_support_acceptance import MODEL, SEED, FixedCandidates, observe


FIXTURE = Path(__file__).with_name("quoted_support_fixture.json")
FIXTURE_SHA256 = "e3a24591b216cc1c47209184126c26117a2746c56d5ec74d242bf7d015df03ba"
PROMPT = """你是景区资料支持检查员。不要写给游客的回答。
先把问句拆成游客真正询问的各项，按原问句顺序，每项写一条 need。不要忽略复合问的任何一项；不要自行添加问题。日期、主体、对象、属性和限定条件要保留在对应项内。
对每项只选能直接回答这一项的公示原句，逐字写到 quotes 中。明确禁止可回答“能否”。同一主体的别的属性、不同对象或在其他条件下成立的内容均不算支持。不要从标题、常识或类似规定推测。没有直接证据或资料相互矛盾，该项 quotes 写空数组。问题能否回答只由候选原句决定。
每项都要单独输出。只输出 JSON 对象，形如 {"items":[{"need":"第一项内容","quotes":[]},{"need":"第二项内容","quotes":[]}]}。"""
MAX_TOKENS = 256


def sentence_sources(documents):
    sources = {}
    for index, document in enumerate(documents):
        for sentence in re.split(r"(?<=[。！？])|\n+", document.content):
            sentence = sentence.strip()
            if sentence:
                if sentence in sources and sources[sentence] != index:
                    raise ValueError("fixture contains a sentence repeated across documents")
                sources[sentence] = index
    return sources


def select_quotes(items, documents, sources):
    if not isinstance(items, list) or not items:
        raise ValueError("no itemized decision")
    needs = set()
    quotes_by_document = {}
    for item in items:
        if not isinstance(item, dict) or set(item) != {"need", "quotes"}:
            raise ValueError("invalid itemized decision")
        need, quotes = item["need"], item["quotes"]
        if not isinstance(need, str) or not need.strip() or need.strip() in needs:
            raise ValueError("missing or repeated request item")
        needs.add(need.strip())
        if not isinstance(quotes, list) or any(not isinstance(q, str) or q not in sources for q in quotes):
            raise ValueError("quote is not a candidate sentence")
        if len(set(quotes)) != len(quotes):
            raise ValueError("repeated quote in one item")
        for quote in quotes:
            quotes_by_document.setdefault(sources[quote], set()).add(quote)
    if any(not item["quotes"] for item in items):
        return []
    selected = []
    for index, document in enumerate(documents):
        if index in quotes_by_document:
            excerpt = "\n".join(q for q in sources if q in quotes_by_document[index])
            selected.append(replace(document, content=excerpt, snippet=excerpt))
    return selected


def judge(port, question, documents, trace):
    sources = sentence_sources(documents)
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": json.dumps({"游客问题": question, "候选原句": list(sources)}, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object", "schema": {
            "type": "object", "required": ["items"], "additionalProperties": False,
            "properties": {"items": {"type": "array", "minItems": 1, "items": {
                "type": "object", "required": ["need", "quotes"], "additionalProperties": False,
                "properties": {"need": {"type": "string"}, "quotes": {
                    "type": "array", "items": {"type": "string", "enum": list(sources)},
                }},
            }}},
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
        body = json.loads(response.read())
        result = body["choices"][0]
        trace["raw_output"] = result["message"]["content"]
        trace["usage"] = body.get("usage")
        if result["finish_reason"] != "stop":
            raise ValueError(f"incomplete judge response: {result['finish_reason']}")
        output = json.loads(trace["raw_output"])
        selected = select_quotes(output["items"], documents, sources)
        trace["items"] = output["items"]
        return selected
    except (OSError, ValueError, TypeError, KeyError, IndexError, http.client.HTTPException) as exc:
        trace["error"] = f"{type(exc).__name__}: {exc}"
        return []
    finally:
        trace["elapsed_ms"] = round((monotonic() - start) * 1000, 1)
        connection.close()


def score(rows):
    positives = [row for row in rows if row["expected"]]
    negatives = [row for row in rows if not row["expected"]]
    summary = {
        "answerable": len(positives), "unsupported": len(negatives),
        "answerable_exact_item_quotes": sum(row["exact_item_quotes"] for row in positives),
        "answerable_without_sources": sum(not row["screened"]["sse_indexes"] for row in positives),
        "unsupported_with_sources": sum(bool(row["screened"]["sse_indexes"]) for row in negatives),
        "unsupported_with_citations": sum(bool(row["screened"]["final_citation_indexes"]) for row in negatives),
        "unsupported_with_parseable_missing_item": sum(bool(row["judge"].get("items")) and not row["screened"]["sse_indexes"] for row in negatives),
        "control_unsupported_with_sources": sum(bool(row["ordinary"]["sse_indexes"]) for row in negatives),
        "judge_errors": sum("error" in row["judge"] for row in rows),
        "alignment_failures": sum(not row[arm]["aligned"] for row in rows for arm in ("ordinary", "screened")),
    }
    return summary


async def run(port):
    data = FIXTURE.read_bytes()
    if sha256(data).hexdigest() != FIXTURE_SHA256:
        raise ValueError("independent fixture SHA-256 mismatch")
    rows = []
    stub = OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub"))
    for case in json.loads(data)["cases"]:
        rag = FixedCandidates(case["documents"])
        sources = sentence_sources(rag.documents)
        assert 0 < len(rag.documents) <= 5
        assert [sorted({sources[q] for q in group}) for group in case["expected_quotes"]] == [sorted(group) for group in case["expected"]]
        trace = {}
        question = case["question"]

        async def filter_documents(documents):
            return await asyncio.to_thread(judge, port, question, documents, trace)

        ordinary = await observe(question, rag, stub)
        screened = await observe(question, rag, stub, filter_documents)
        predicted = [sorted(item["quotes"]) for item in trace.get("items", [])]
        expected = [sorted(group) for group in case["expected_quotes"]]
        exact = bool(expected and screened["aligned"] and predicted == expected)
        rows.append({**case, "ordinary": ordinary, "screened": screened, "judge": trace, "exact_item_quotes": exact})
    summary = score(rows)
    eligible = (summary["answerable_exact_item_quotes"] == summary["answerable"]
                and summary["unsupported_with_parseable_missing_item"] == summary["unsupported"]
                and not (summary["unsupported_with_citations"] or summary["judge_errors"] or summary["alignment_failures"]))
    return {"commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "fixture_sha256": sha256(data).hexdigest(), "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
            "prompt_sha256": sha256(PROMPT.encode()).hexdigest(), "model": MODEL, "seed": SEED,
            "max_tokens": MAX_TOKENS, "platform": platform.platform(), "python": platform.python_version(),
            "summary": summary, "eligible_for_manual_review": eligible, "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve().parent.stat().st_mode & 0o077:
        parser.error("use a private output directory")
    with args.output.open("x", encoding="utf-8") as handle:
        args.output.chmod(0o600)
        results = asyncio.run(run(args.port))
        json.dump(results, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps({key: results[key] for key in ("summary", "eligible_for_manual_review")}, indent=2))
    return 0 if results["eligible_for_manual_review"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
