"""Read-only verification. Fraction arithmetic is independent of the Decimal cleaning path."""
import csv, json, sys, hashlib
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path
import unicodedata


def require(condition, detail):
    if not condition:
        raise ValueError("audit mismatch: " + str(detail))


def verify(p):
    def load(name):
        with (p / name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, strict=True))

    q = json.loads((p / "quality.json").read_text(encoding="utf8"))
    for filename in ["cells.csv", "rules.json", "audit.py", "ledger.csv", "clean.csv"]:
        require(
            hashlib.sha256((p / filename).read_bytes()).hexdigest() == q["sha256"][filename],
            filename,
        )
    rules = json.loads((p / "rules.json").read_text(encoding="utf-8-sig"), parse_float=str)[
        "metrics"
    ]
    raw, log, clean = map(load, ["cells.csv", "ledger.csv", "clean.csv"])
    require(len(raw) == len(log) == len({r["source"] for r in log}), "input coverage")
    groups = defaultdict(list)
    metrics = defaultdict(list)
    for k in rules:
        metrics[k] = []
    for original, r in zip(raw, log):
        loc = r["source"]
        require(all(r[k] == v for k, v in original.items()), loc)
        metrics[r["metric"]].append(r)
        if r["key"].strip():
            groups[r["key"], r["metric"]].append(r)
        if r["qc"] != "ok":
            require(r["action"] == "hold", loc)
        else:
            require(r["key"].strip() and r["candidate"] != "", loc)
        if r["action"] != "keep":
            require(r["clean"] == "", loc)
        if r["candidate"] == "":
            require(r["action"] == "hold", loc)
            continue
        m = rules[r["metric"]]
        norm = lambda s: unicodedata.normalize("NFC", s.strip().replace("µ", "μ"))
        [(a, b)] = [pair for u, pair in m["units"].items() if norm(u) == norm(r["unit"])]
        text = r["value"].strip().replace("−", "-")
        if m.get("decimal") == ",":
            text = text.replace(",", ".")
        value = F(r["candidate"])
        require((value - F(b)) / F(a) == F(text) == F(r["normalized"]), loc)
        require(
            F(a) == F(r["scale"]) and F(b) == F(r["offset"]) and r["target"] == m["target"], loc
        )
        if r["qc"] == "ok":
            require(r["value"].strip() not in m.get("codes", {}), loc)
            if "min" in m:
                require(
                    value > F(m["min"]) or (not m.get("open_min") and value == F(m["min"])), loc
                )
            if "max" in m:
                require(
                    value < F(m["max"]) or (not m.get("open_max") and value == F(m["max"])), loc
                )
            if m.get("integer"):
                require(value.denominator == 1, loc)
            if "allowed" in m:
                require(value in map(F, m["allowed"]), loc)
    for k, group in groups.items():
        valid = [r for r in group if r["qc"] == "ok"]
        values = {F(r["candidate"]) for r in valid}
        for i, r in enumerate(valid):
            expected = "conflict" if len(values) > 1 else ("duplicate" if i else "keep")
            require(r["action"] == expected, k)
            if expected == "duplicate":
                require(r["link"] == valid[0]["source"], k)
            if expected == "keep":
                require(r["clean"] == r["candidate"], k)
    expected = [
        {k: r[k] for k in ["source", "key", "metric", "clean", "target"]}
        for r in log
        if r["action"] == "keep"
    ]
    require(expected == clean, "clean projection")
    require(set(metrics) == set(q["by_metric"]), "metric set")
    require(
        q["duplicate_key_groups"] == sum(len(g) > 1 for g in groups.values()), "duplicate groups"
    )
    for stats, rows in [(q, log)] + [(q["by_metric"][k], v) for k, v in metrics.items()]:
        require(
            len(rows) == stats["n"] and Counter(r["action"] for r in rows) == stats["actions"],
            "actions",
        )
        issues = Counter(code for r in rows for code in r["qc"].split("|") if code != "ok")
        require(issues == stats["issues"], "issue counts")
        blanks = sum(not r["value"].strip() for r in rows)
        require(
            blanks == stats["raw_blank"]
            and stats["raw_blank_rate"] == (blanks / len(rows) if rows else None),
            "blanks",
        )
        kept = [r for r in rows if r["action"] == "keep"]
        require(
            sum(F(r["scale"]) != 1 or F(r["offset"]) != 0 for r in kept) == stats["converted_kept"],
            "units",
        )
        require(
            sum(r["value"] != r["clean"] or r["unit"] != r["target"] for r in kept)
            == stats["changed_kept"],
            "edits",
        )
        require(
            len({(r["key"], r["metric"]) for r in rows if r["action"] == "conflict"})
            == stats["conflicts"],
            "conflicts",
        )
    print("Verified:", len(raw), "source cells,", len(clean), "kept,", len(metrics), "metrics")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
