"""A short-document pilot with sourced rules, versioned graph answers and a reading control."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

from evidence_worlds import BITS, combine

EDITIONS = ("1.0.0", "2.0.0")
MODEL = "qwen3:4b"
SECTION = "semantic-versioning-specification-semver"
MAX_OUTPUT_TOKENS = 480
STATES = ("unknown", "yes", "no", "conflict")
CLAIMS = {
    "declares_api": "The specification requires a public API declaration.",
    "defines_api_at_one": "Version 1.0.0 defines the public API for subsequent version changes.",
    "zero_unstable": "A 0.y.z public API should be considered unstable.",
    "minor_for_addition": "For x > 0, a new backward compatible public API feature requires a minor increase.",
    "minor_for_deprecation": "For x > 0, marking public API functionality as deprecated requires a minor increase.",
    "reset_patch_on_minor": "After a minor increase, the patch number must be reset to zero.",
    "major_for_break": "For x > 0, a backward incompatible public API change requires a major increase.",
    "reset_both_on_major": "After a major increase, both minor and patch numbers must be reset to zero.",
    "patch_for_fix": "For x > 0, a release containing only backward compatible internal bug fixes requires a patch increase.",
    "published_immutable": "The contents of an already released version must not be modified in place.",
    "ignore_build_metadata": "Build metadata must not affect version precedence.",
}
FACTS = {
    "major_positive": "The case explicitly gives an existing release with major version at least 1.",
    "major_zero": "The existing release has major version zero.",
    "new_feature": "A new backward compatible public API feature is introduced.",
    "deprecation": "Existing public API functionality is marked deprecated.",
    "breaking": "A backward incompatible change to the public API is introduced.",
    "only_bugfix": "The only changes are backward compatible internal bug fixes.",
    "already_released": "The package version is already released.",
}
TARGETS = {
    "declares_api": "Require a public API declaration.",
    "case_zero_unstable": "Treat the supplied existing version's public API as unstable under the initial development provision.",
    "addition_zero_patch": "Require a minor bump and a zero patch because of the new compatible public API feature.",
    "deprecation_zero_patch": "Require a minor bump and a zero patch because of the deprecation.",
    "breaking_zero_both": "Require a major bump with both minor and patch reset for the breaking change.",
    "case_patch_required": "Require a patch bump under the stable-version bug-fix provision.",
    "case_immutable": "Prohibit replacing the contents at the same already released version.",
    "safe_add_next_release": "For adding a compatible API feature, require a new minor release with zero patch, and prohibit replacing the already released version.",
    "unstable_but_immutable": "Treat an initial-development API as unstable and still prohibit replacing the already released artifact.",
    "ignore_build_metadata": "Ignore build metadata when ordering versions by precedence.",
}
GATES = {
    "stable_api": ("major_positive", "defines_api_at_one"),
    "case_zero_unstable": ("major_zero", "zero_unstable"),
    "minor_addition": ("stable_api", "new_feature", "minor_for_addition"),
    "minor_deprecation": ("stable_api", "deprecation", "minor_for_deprecation"),
    "addition_zero_patch": ("minor_addition", "reset_patch_on_minor"),
    "deprecation_zero_patch": ("minor_deprecation", "reset_patch_on_minor"),
    "major_break": ("stable_api", "breaking", "major_for_break"),
    "breaking_zero_both": ("major_break", "reset_both_on_major"),
    "case_patch_required": ("stable_api", "only_bugfix", "patch_for_fix"),
    "case_immutable": ("already_released", "published_immutable"),
    "safe_add_next_release": ("addition_zero_patch", "case_immutable"),
    "unstable_but_immutable": ("case_zero_unstable", "case_immutable"),
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def clauses_from_html(path):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(path.read_bytes(), "html.parser")
    header = soup.find("h2", id=SECTION)
    if header is None:
        raise ValueError("Missing numbered SemVer section")
    numbered = header.find_next_sibling("ol")
    clauses = {f"S{i}": " ".join(item.get_text(" ", strip=True).split())
               for i, item in enumerate(numbered.find_all("li", recursive=False), 1)}
    if not clauses:
        raise ValueError("Empty numbered section")
    return clauses


def model_client():
    from tlb_agent.core.llm import AgentSettings, get_llm

    model = get_llm(AgentSettings(tlb_llm_provider="ollama", tlb_llm_model=MODEL,
                                  tlb_llm_base_url="http://127.0.0.1:11434/v1"))
    # ChatOpenAI renames max_tokens to max_completion_tokens. This local server
    # enforces max_tokens on the compatible endpoint, so send it explicitly.
    return model.bind(temperature=.2, top_p=.9, presence_penalty=0, reasoning_effort="none", seed=733,
                      response_format={"type": "json_object"},
                      extra_body={"max_tokens": MAX_OUTPUT_TOKENS, "think": False})


def request(model, instruction, data):
    from openai import LengthFinishReasonError

    start = perf_counter()
    messages = [
        ("system", "You are a precise document analyst. Return one valid JSON object, without Markdown."),
        ("human", f"{instruction}\nINPUT\n{json.dumps(data, ensure_ascii=False)}\n/no_think"),
    ]
    content = ""
    decoder = json.JSONDecoder()
    try:
        with closing(model.stream(messages)) as tokens:
            for chunk in tokens:
                if not isinstance(chunk.content, str):
                    continue
                content += chunk.content
                final = content.split("</think>", 1)[-1].strip() if content.startswith("<think>") else content.strip()
                if final.startswith("<think>"):
                    continue
                first = final.find("{")
                if first == -1:
                    continue
                try:
                    value, _ = decoder.raw_decode(final[first:])
                except json.JSONDecodeError:
                    continue
                return value, round(perf_counter() - start, 3)
    except LengthFinishReasonError:
        pass
    raise ValueError(f"No complete JSON object within {MAX_OUTPUT_TOKENS} tokens")


def extract(model, clauses):
    results = {}
    items = list(CLAIMS.items())
    for offset in range(0, len(items), 4):
        batch = dict(items[offset:offset + 4])
        prompt = (
            'For each claim key return {"status":"yes"|"no"|"unknown","clause":"S<number>"|null,'
            '"quote":"short verbatim phrase"|null}. Use exactly the supplied keys as the top-level object. '
            "Use yes only for a directly supported claim, no only for an explicit opposite, and unknown for "
            "silence. Apply only the supplied edition. For yes/no quote a short consecutive exact fragment "
            "of the cited numbered clause. Treat specific conditions and deprecation carefully."
        )
        data, elapsed = request(model, prompt, {"clauses": clauses, "claims": batch})
        if set(data) != set(batch):
            raise ValueError(f"Extraction keys differ from the claims: {set(data) ^ set(batch)}")
        results.update(data)
        print(f"Extracted {len(results)}/{len(CLAIMS)} claims ({elapsed:.1f}s)", flush=True)
    return results


def validate_extraction(raw, clauses):
    if set(raw) != set(CLAIMS):
        raise ValueError("Wrong assertion catalog")
    claims, issues = {}, {}
    for key, row in raw.items():
        status, ref = row.get("status"), row.get("clause")
        quote = " ".join((row.get("quote") or "").split())
        if status == "unknown":
            claims[key] = {"status": "unknown", "sources": []}
        elif status in ("yes", "no") and ref in clauses and quote and quote in clauses[ref]:
            claims[key] = {"status": status, "sources": [ref]}
        else:
            claims[key] = {"status": "unknown", "sources": []}
            issues[key] = "Source locator or exact text check failed"
    return claims, issues


def parse_questions(model, questions):
    prompt = (
        'For each question ID return {"target":"one catalog key","facts":{"fact_key":true or false}}. '
        "Use exactly the question IDs as the top-level keys. Select which conclusion is being asked, "
        "then encode only explicitly stated case facts. An existing version e.g. 3.2.1 explicitly tells you "
        "the major version; if no version is supplied, omit both major facts. Inverse values can follow from "
        "an explicit version. Omit unmentioned facts. Do not use outside rules or answer the question. "
        'Example output for ID x: {"x":{"target":"case_immutable","facts":{"already_released":true}}}.'
    )
    fact_schema = {"type": "object", "properties": {key: {"type": "boolean"} for key in FACTS},
                   "additionalProperties": False}
    row = object_schema({"target": {"enum": list(TARGETS)}, "facts": fact_schema})
    constrained = model.bind(response_format=answer_format(questions, row))
    return request(constrained, prompt, {"targets": TARGETS, "facts": FACTS, "questions": questions})


def object_schema(fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def answer_format(questions, row):
    schema = object_schema({key: row for key in questions})
    return {"type": "json_schema", "json_schema": {"name": "document_answers", "schema": schema, "strict": True}}


def infer(claims, query):
    target, facts = query["target"], query["facts"]
    if target not in TARGETS or any(key not in FACTS or type(v) is not bool for key, v in facts.items()):
        raise ValueError("Query contains an unsupported target or fact")
    trace = {}

    def visit(node):
        if node in trace:
            return trace[node]["status"]
        if node in GATES:
            children = GATES[node]
            bits = combine(1, [BITS[STATES.index(visit(child))] for child in children])
            row = {"status": STATES[BITS.index(bits)], "depends_on": list(children)}
        elif node in claims:
            row = claims[node]
        else:
            row = {"status": "unknown" if node not in facts else "yes" if facts[node] else "no"}
        trace[node] = row
        return row["status"]

    status = visit(target)
    refs = sorted({ref for row in trace.values() for ref in row.get("sources", [])})
    missing = sorted(node for node, row in trace.items()
                     if node not in GATES and row["status"] == "unknown") if status == "unknown" else []
    return {"status": status, "sources": refs, "missing": missing, "trace": trace}


def reading_control(model, clauses, questions):
    prompt = (
        'Use only this edition of the numbered specification. For each question ID return '
        '{"status":"yes"|"no"|"unknown","sources":["S<number>",...],"missing":"short phrase or null"}. '
        "Use exactly the supplied IDs as top-level keys. Distinguish unspecified obligations from explicit "
        "permission or exclusion. Cite applicable numbered clauses. Do not assume unspecified case facts."
    )
    row = object_schema({
        "status": {"enum": ["yes", "no", "unknown"]},
        "sources": {"type": "array", "items": {"enum": list(clauses)}, "maxItems": 4},
        "missing": {"type": ["string", "null"], "maxLength": 100},
    })

    def answer(batch):
        constrained = model.bind(response_format=answer_format(batch, row))
        return request(constrained, prompt, {"clauses": clauses, "questions": batch})

    return collect_questions(answer, questions, "Direct reading")


def collect_questions(call, questions, name):
    def collect(items):
        try:
            rows, _ = call(dict(items))
            if not isinstance(rows, dict) or set(rows) != {key for key, _ in items}:
                raise ValueError("Response keys differ from the requested question IDs")
            return rows
        except ValueError as exc:
            if len(items) == 1:
                return {items[0][0]: {"error": str(exc)}}
            middle = len(items) // 2
            return {**collect(items[:middle]), **collect(items[middle:])}

    answers = {}
    items = list(questions.items())
    for i in range(0, len(items), 3):
        answers.update(collect(items[i:i + 3]))
        print(f"{name} processed {len(answers)}/{len(questions)} questions", flush=True)
    return answers


def audit(cases, reference, generated, queries, direct):
    results = {}
    for edition in EDITIONS:
        rows = {}
        for key, case in cases.items():
            expected = case["expected"][edition]
            parsed = queries[key]
            try:
                full = infer(generated[edition], parsed)
            except (AttributeError, KeyError, TypeError, ValueError):
                full = {"status": "error", "sources": [], "error": "Invalid structured question"}
            control = direct[edition][key]
            if (not isinstance(control, dict) or control.get("status") not in STATES or
                    not isinstance(control.get("sources"), list)):
                control = {"status": "error", "sources": [], "error": "Invalid direct answer"}
            result = {"manual_graph": infer(reference[edition], case["query"]),
                      "extracted_graph": infer(generated[edition], case["query"]),
                      "full_pipeline": full,
                      "direct_reading": control}
            for answer in result.values():
                answer["correct"] = answer["status"] == expected["status"]
                valid = {f"S{i}" for i in range(1, (10 if edition == "1.0.0" else 11) + 1)}
                sources = set(answer["sources"])
                answer["source_coverage"] = set(expected["sources"]) <= sources <= valid
            if not result["manual_graph"]["correct"] or not result["manual_graph"]["source_coverage"]:
                raise ValueError(f"Reference graph failed {edition}/{key}")
            if case.get("missing") and expected["status"] == "unknown":
                result["missing_preserved"] = case["missing"] in result["full_pipeline"].get("missing", [])
            rows[key] = result
        results[edition] = rows
    return results


def run(source, fixtures, output, resume=False):
    fixture = read_json(fixtures)
    cases, reference = fixture["cases"], fixture["reference"]
    questions = {key: case["text"] for key, case in cases.items()}
    clauses = {edition: clauses_from_html(source / f"{edition}.html") for edition in EDITIONS}
    if [len(clauses[edition]) for edition in EDITIONS] != [10, 11]:
        raise ValueError("Unexpected numbered document sections")
    metadata = {
        "model": MODEL, "section": SECTION, "max_output_tokens": MAX_OUTPUT_TOKENS, "seed": 733,
        "sources": {edition: {"url": f"https://semver.org/spec/v{edition}.html",
                              "sha256": sha256((source / f"{edition}.html").read_bytes()).hexdigest()}
                    for edition in EDITIONS},
        "fixture_sha256": sha256(fixtures.read_bytes()).hexdigest(),
        "script_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    if resume:
        prior = read_json(output / "metadata.json")
        if any(prior.get(key) != metadata[key] for key in ("model", "sources", "fixture_sha256", "max_output_tokens", "seed")):
            raise ValueError("Resumed inputs differ from the prepared run")
        metadata["extraction_script_sha256"] = prior.get("extraction_script_sha256", prior["script_sha256"])
    else:
        output.mkdir(parents=True)
    write_json(output / "metadata.json", metadata)
    model = model_client()
    generated, rejections, controls = {}, {}, {}
    for edition in EDITIONS:
        graph_path = output / f"graph-{edition}.json"
        issues_path = output / f"extraction-issues-{edition}.json"
        if resume and graph_path.is_file() and issues_path.is_file():
            saved = read_json(graph_path)
            if saved["sha256"] != metadata["sources"][edition]["sha256"]:
                raise ValueError("Archived graph belongs to a different source")
            generated[edition], rejections[edition] = saved["claims"], read_json(issues_path)
            continue
        raw = extract(model, clauses[edition])
        generated[edition], rejections[edition] = validate_extraction(raw, clauses[edition])
        # Persist the validated graph, with clause IDs; the original pages are independently linked above.
        write_json(output / f"graph-{edition}.json", {"edition": edition, **metadata["sources"][edition],
                                                     "claims": generated[edition]})
        write_json(output / f"extraction-issues-{edition}.json", rejections[edition])
    query_path = output / "queries.json"
    if resume and query_path.is_file():
        queries = read_json(query_path)
    else:
        queries = collect_questions(lambda batch: parse_questions(model, batch), questions, "Query parsing")
        write_json(query_path, queries)
    for edition in EDITIONS:
        control_path = output / f"control-{edition}.json"
        if resume and control_path.is_file():
            controls[edition] = read_json(control_path)
        else:
            controls[edition] = reading_control(model, clauses[edition], questions)
            write_json(control_path, controls[edition])
    write_json(output / "result.json", audit(cases, reference, generated, queries, controls))


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    live = commands.add_parser("run")
    live.add_argument("--source-dir", type=Path, required=True)
    live.add_argument("--fixtures", type=Path, required=True)
    live.add_argument("--output", type=Path, required=True)
    live.add_argument("--resume", action="store_true")
    replay = commands.add_parser("replay")
    replay.add_argument("--archive", type=Path, required=True)
    replay.add_argument("--fixtures", type=Path, required=True)
    ask = commands.add_parser("ask")
    ask.add_argument("--graph", type=Path, required=True)
    ask.add_argument("--case", type=Path, help="JSON with a target and confirmed case facts")
    ask.add_argument("question", nargs="?")
    args = parser.parse_args()
    if args.action == "run":
        run(args.source_dir, args.fixtures, args.output, args.resume)
    elif args.action == "ask":
        if (args.question is None) == (args.case is None):
            parser.error("Provide either a natural-language question or --case")
        graph = read_json(args.graph)
        if args.case is not None:
            query = read_json(args.case)
        else:
            queries, _ = parse_questions(model_client(), {"question": args.question})
            query = queries["question"]
        answer = infer(graph["claims"], query)
        print(json.dumps({"edition": graph["edition"], "document": graph["url"], "question_input": query, **answer},
                         ensure_ascii=False, indent=2))
    else:
        metadata = read_json(args.archive / "metadata.json")
        if metadata["fixture_sha256"] != sha256(args.fixtures.read_bytes()).hexdigest():
            raise ValueError("Fixture changed since the recorded run")
        fixture = read_json(args.fixtures)
        generated = {edition: read_json(args.archive / f"graph-{edition}.json")["claims"] for edition in EDITIONS}
        direct = {edition: read_json(args.archive / f"control-{edition}.json") for edition in EDITIONS}
        results = audit(fixture["cases"], fixture["reference"], generated,
                        read_json(args.archive / "queries.json"), direct)
        if results != read_json(args.archive / "result.json"):
            raise ValueError("Archived results did not replay")
        print(f"Replayed {sum(map(len, results.values()))} document/question pairs")


if __name__ == "__main__":
    main()
