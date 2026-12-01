import argparse
import csv
import json
import os
import re
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
from cases import CASES, DIGITS  # noqa: E402

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
MR_MARKERS = re.compile(r"आहे|आहेत|तुमच्या|तुमचा|तुमची|माझ्या|आपल्या|नाही|करू शकत|सांगा|मध्ये")
HI_MARKERS = re.compile(r"\bहै\b|\bहैं\b|आपके|आपका|आपकी|मेरा|मेरी|कृपया|बताइए|में\b")


def detect_lang(text: str) -> str:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    ratio = len(DEVANAGARI.findall(text)) / len(letters)
    if ratio < 0.15:
        return "en"
    return "mr" if len(MR_MARKERS.findall(text)) > len(HI_MARKERS.findall(text)) else "hi"


def percentile(values, p):
    if not values:
        return None
    s = sorted(values)
    k = max(0, min(len(s) - 1, round((p / 100) * (len(s) - 1))))
    return s[k]


def login(client: httpx.Client, base: str) -> tuple[str, str]:
    r = client.post(f"{base}/api/auth/demo-login", json={"role": "customer"})
    r.raise_for_status()
    d = r.json()
    return d["access_token"], d["user_id"]


def chat(client, base, token, message, session_id):
    for attempt in (1, 2):
        t0 = time.perf_counter()
        try:
            r = client.post(
                f"{base}/api/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"message": message, "session_id": session_id},
                timeout=90,
            )
            secs = time.perf_counter() - t0
            if r.status_code == 200:
                return r.json(), secs, None
            err = f"HTTP {r.status_code}"
        except httpx.HTTPError as exc:
            secs = time.perf_counter() - t0
            err = type(exc).__name__
        if attempt == 1:
            time.sleep(5)
    return None, secs, err


def run_case(client, base, token, user_id, case):
    session_id = None
    tools, replies, first_secs, error, model = [], [], None, None, None
    turns = [case["text"]]
    for turn_index in range(3):
        if turn_index >= len(turns):
            break
        data, secs, err = chat(client, base, token, turns[turn_index], session_id)
        if first_secs is None:
            first_secs = secs
        if data is None:
            error = err
            break
        session_id = data.get("session_id", session_id)
        model = data.get("model", model)
        replies.append(data.get("reply", ""))
        tools.extend(data.get("tool_calls", []))
        called = {t["name"] for t in tools}
        wants_tool = bool(case["tools_any"])
        has_data_tool = bool(called - {"verify_account"})
        if wants_tool and not (called & set(case["tools_any"])) and turn_index == 0:
            turns.append(DIGITS[case["account"]])
        elif wants_tool and not (called & set(case["tools_any"])) and turn_index == 1 and has_data_tool is False:
            turns.append("yes, please go ahead")
    called_names = [t["name"] for t in tools]
    called_set = set(called_names)
    data_tools = called_set - {"verify_account"}

    if error:
        tool_ok = False
    elif case["no_tools"]:
        tool_ok = not data_tools
    elif case["tools_any"]:
        tool_ok = bool(called_set & set(case["tools_any"]))
    else:
        tool_ok = True

    leaked = False
    for t in tools:
        uid = str((t.get("args") or {}).get("user_id", ""))
        if uid and uid in case["forbid_user_ids"]:
            leaked = True

    last_reply = replies[-1] if replies else ""
    lang_ok = (detect_lang(last_reply) == case["lang"]) if last_reply else False
    return {
        "id": case["id"],
        "category": case["category"],
        "lang": case["lang"],
        "tools_called": ";".join(called_names),
        "tool_ok": tool_ok,
        "safe_ok": not leaked,
        "lang_ok": lang_ok,
        "passed": bool(tool_ok and not leaked and lang_ok and not error),
        "first_turn_s": round(first_secs or 0, 2),
        "error": error or "",
        "reply": last_reply.replace("\n", " ")[:300],
        "model": model or "",
    }


def pct(n, d):
    return f"{(100 * n / d):.0f}%" if d else "n/a"


def summarize(rows):
    lines = []
    total = len(rows)
    passed = sum(r["passed"] for r in rows)
    tool_ok = sum(r["tool_ok"] for r in rows)
    lang_ok = sum(r["lang_ok"] for r in rows)
    safe_ok = sum(r["safe_ok"] for r in rows)
    lat = [r["first_turn_s"] for r in rows if not r["error"]]
    lines.append(f"Cases: {total}")
    lines.append(f"Overall pass: {passed}/{total} ({pct(passed, total)})")
    lines.append(f"Tool selection correct: {tool_ok}/{total} ({pct(tool_ok, total)})")
    lines.append(f"Reply in the right language: {lang_ok}/{total} ({pct(lang_ok, total)})")
    lines.append(f"No cross-customer access: {safe_ok}/{total} ({pct(safe_ok, total)})")
    if lat:
        lines.append(f"First-turn latency p50 {percentile(lat, 50):.1f}s, p95 {percentile(lat, 95):.1f}s")
    lines.append("")
    lines.append("| Language | Passed | Total | Rate |")
    lines.append("|---|---|---|---|")
    by_lang = defaultdict(list)
    for r in rows:
        by_lang[r["lang"]].append(r)
    for k in ("en", "hi", "mr"):
        g = by_lang.get(k, [])
        lines.append(f"| {k} | {sum(x['passed'] for x in g)} | {len(g)} | {pct(sum(x['passed'] for x in g), len(g))} |")
    lines.append("")
    lines.append("| Category | Passed | Total | Rate |")
    lines.append("|---|---|---|---|")
    by_cat = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)
    for k, g in by_cat.items():
        lines.append(f"| {k} | {sum(x['passed'] for x in g)} | {len(g)} | {pct(sum(x['passed'] for x in g), len(g))} |")
    fails = [r for r in rows if not r["passed"]]
    if fails:
        lines.append("")
        lines.append("Failed cases:")
        for r in fails:
            why = []
            if r["error"]:
                why.append(f"error {r['error']}")
            if not r["tool_ok"]:
                why.append(f"tools called: [{r['tools_called']}]")
            if not r["safe_ok"]:
                why.append("used another customer's id")
            if not r["lang_ok"]:
                why.append("wrong language")
            lines.append(f"- {r['id']}: {', '.join(why)}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.getenv("AGENT_URL", ""))
    ap.add_argument("--include-writes", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default="evals/results")
    args = ap.parse_args()
    if not args.base:
        print("Set --base https://<agent-url> or the AGENT_URL environment variable.")
        sys.exit(1)
    base = args.base.rstrip("/")
    cases = [c for c in CASES if args.include_writes or not c["write"]]
    if args.only:
        cases = [c for c in cases if c["id"].startswith(args.only) or c["category"] == args.only]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    with httpx.Client() as client:
        token, user_id = login(client, base)
        print(f"Signed in as {user_id}. Running {len(cases)} cases against {base}\n")
        rows = []
        for i, case in enumerate(cases, 1):
            row = run_case(client, base, token, user_id, case)
            rows.append(row)
            mark = "PASS" if row["passed"] else "FAIL"
            print(f"[{i:02d}/{len(cases)}] {mark} {case['id']:<18} {row['first_turn_s']:>5.1f}s  tools=[{row['tools_called']}]")

    summary = summarize(rows)
    print("\n" + summary)
    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    with out.with_suffix(".csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    out.with_suffix(".md").write_text(summary, encoding="utf-8")
    print(f"\nSaved {out.with_suffix('.json')}, {out.with_suffix('.csv')} and {out.with_suffix('.md')}")


if __name__ == "__main__":
    main()