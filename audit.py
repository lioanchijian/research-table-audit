"""Cell-level audit engine 1.1. Python 3.9+, standard library."""
import csv, json, sys, re, hashlib, unicodedata, shutil
from pathlib import Path
from decimal import Decimal as D, getcontext, Inexact
from collections import Counter, defaultdict

getcontext().prec = 100
getcontext().traps[Inexact] = True


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def token(x):
    return unicodedata.normalize("NFC", x.strip()).replace("µ", "μ")


def number(s):
    s = str(s).strip().replace("−", "-")
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", s):
        raise ValueError(s)
    d = D(s)
    if abs(d.adjusted()) > 500:
        raise ValueError(s)
    return d


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate configuration key")
    return obj


def config_json(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique, parse_float=str
    )


def validate(rules):
    for name, m in rules.items():
        if not name.strip() or not m["units"] or not isinstance(m["target"], str):
            raise ValueError("invalid metric: " + name)
        if m.get("decimal", ".") not in (".", ","):
            raise ValueError("unsupported decimal separator: " + name)
        if len({token(k) for k in m["units"]}) != len(m["units"]):
            raise ValueError("unit alias collision: " + name)
        for scale, offset in m["units"].values():
            if not number(scale):
                raise ValueError("zero scale: " + name)
            number(offset)
        if "min" in m and "max" in m and number(m["min"]) > number(m["max"]):
            raise ValueError("inverted bounds: " + name)
        for label in m.get("codes", {}).values():
            if label in ("ok", "") or "|" in label:
                raise ValueError("reserved code: " + label)


def parse_value(s, m):
    if m.get("decimal") == ",":
        if "." in s:
            raise ValueError("ambiguous decimal")
        s = s.replace(",", ".")
    return number(s)


def assess(r, rules):
    m = rules.get(r["metric"])
    r.update(rule_ref="", normalized="", scale="", offset="", steps="")
    if not m:
        return "unknown_metric", "", ""
    r["rule_ref"] = m.get("ref", "metrics/" + r["metric"])
    u, s = token(r["unit"]), r["value"].strip()
    units = {token(k): v for k, v in m["units"].items()}
    flags = []
    if u not in units:
        flags.append("unknown_unit")
    if s in m.get("codes", {}):
        flags.append(m["codes"][s])
    elif not s:
        flags.append("missing")
    elif s.startswith(("<", ">", "≤", "≥")):
        flags.append("censored")
    else:
        try:
            v = parse_value(s, m)
        except ValueError:
            flags.append("parse_error")
        else:
            r["normalized"] = str(v)
            if m.get("numeric_codes"):
                for code, label in m.get("codes", {}).items():
                    try:
                        sentinel = parse_value(code, m)
                    except ValueError:
                        continue
                    if sentinel == v:
                        flags.append(label)
                        break
    if flags:
        return "|".join(flags), "", m["target"]
    scale, offset = map(number, units[u])
    r.update(scale=str(scale), offset=str(offset))
    ops = []
    if s != r["value"]:
        ops.append("trim")
    if "−" in s:
        ops.append("minus")
    if "," in s:
        ops.append("decimal_comma")
    if "e" in s.lower():
        ops.append("exponent")
    if r["unit"] != u:
        ops.append("unit_normalize")
    if u != token(m["target"]):
        ops.append("unit_map")
    if (scale, offset) != (1, 0):
        ops.append("affine")
    r["steps"] = "|".join(ops)
    x = v * scale + offset
    if "min" in m and (x < number(m["min"]) or (m.get("open_min") and x == number(m["min"]))):
        flags.append("below_min")
    if "max" in m and (x > number(m["max"]) or (m.get("open_max") and x == number(m["max"]))):
        flags.append("above_max")
    if "allowed" in m and x not in map(number, m["allowed"]):
        flags.append("domain")
    if m.get("integer") and x != x.to_integral_value():
        flags.append("noninteger")
    return "|".join(flags) or "ok", format(x, "f"), m["target"]


def run(src, config, out):
    rules = config_json(config)["metrics"]
    validate(rules)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError("use a fresh output directory")
    fields = "source key metric value unit".split()
    rows, groups, seen = [], defaultdict(list), set()
    with src.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        if reader.fieldnames != fields:
            raise ValueError("expected " + ",".join(fields))
        for r in reader:
            if None in r or None in r.values():
                raise ValueError("ragged CSV")
            loc = r["source"]
            if not loc.strip() or loc in seen:
                raise ValueError("need unique cell locator: " + loc)
            seen.add(loc)
            qc, x, u = assess(r, rules)
            r.update(qc=qc, candidate=x, target=u, action="hold", link="", clean="")
            rows.append(r)
            if not r["key"].strip():
                r["qc"] = "missing_key|" + qc if qc != "ok" else "missing_key"
            else:
                groups[r["key"], r["metric"]].append(r)
    for g in groups.values():
        valid = [r for r in g if r["qc"] == "ok"]
        if len(g) > 1:
            for r in g:
                r["link"] = g[0]["source"]
        if len({D(r["candidate"]) for r in valid}) > 1:
            for r in valid:
                r["action"] = "conflict"
        elif valid:
            first = valid[0]
            first.update(action="keep", clean=first["candidate"])
            for r in valid[1:]:
                r.update(action="duplicate", link=first["source"])
    out.mkdir(parents=True, exist_ok=True)
    for p, name in [(src, "cells.csv"), (config, "rules.json"), (Path(__file__), "audit.py")]:
        if p.resolve() != (out / name).resolve():
            shutil.copyfile(p, out / name)
    for name, data, cols in [
        (
            "ledger",
            rows,
            fields
            + " qc candidate target action link clean rule_ref normalized scale offset steps".split(),
        ),
        (
            "clean",
            [r for r in rows if r["action"] == "keep"],
            "source key metric clean target".split(),
        ),
    ]:
        with (out / (name + ".csv")).open("w", encoding="utf8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(data)

    def read(name):
        with (out / name).open(encoding="utf8", newline="") as f:
            return list(csv.DictReader(f))

    log, clean = read("ledger.csv"), read("clean.csv")
    expected = [
        {k: r[k] for k in ("source", "key", "metric", "clean", "target")}
        for r in log
        if r["action"] == "keep"
    ]
    if (
        rows != log
        or len({(r["key"], r["metric"]) for r in clean}) != len(clean)
        or clean != expected
    ):
        raise ValueError("on-disk reconciliation failed")

    def summary(g):
        blanks = sum(not r["value"].strip() for r in g)
        return dict(
            n=len(g),
            actions=dict(Counter(r["action"] for r in g)),
            raw_blank=blanks,
            raw_blank_rate=blanks / len(g) if g else None,
            conflicts=len({(r["key"], r["metric"]) for r in g if r["action"] == "conflict"}),
            converted_kept=sum("affine" in r["steps"] and r["action"] == "keep" for r in g),
            issues=dict(Counter(q for r in g for q in r["qc"].split("|") if q != "ok")),
            changed_kept=sum(
                r["action"] == "keep" and (r["value"], r["unit"]) != (r["clean"], r["target"])
                for r in g
            ),
        )

    stats = summary(log)
    by = defaultdict(list)
    for name in rules:
        by[name] = []
    for r in log:
        by[r["metric"]].append(r)
    stats.update(
        by_metric={k: summary(v) for k, v in by.items()},
        duplicate_key_groups=sum(len(g) > 1 for g in groups.values()),
        empty=not log,
        python=sys.version.split()[0],
        sha256={
            k: digest(out / k)
            for k in ["cells.csv", "rules.json", "audit.py", "ledger.csv", "clean.csv"]
        },
    )
    (out / "quality.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(stats["n"], stats["actions"], stats["issues"])


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
