"""Map one CSV/TSV or JSON record list to ledger cells, preserving record references."""
import csv, json, shutil, sys
from pathlib import Path
from audit import run, config_json, digest, unique


def records(path, layout):
    with path.open(encoding=layout.get("encoding", "utf-8-sig"), newline="") as f:
        if layout.get("format") == "json":
            obj = json.load(f, parse_int=str, parse_float=str, object_pairs_hook=unique)
            for k in layout.get("path", []):
                obj = obj[k]
            if not isinstance(obj, list):
                raise ValueError("expected record list")
            for r in obj:
                if not isinstance(r, dict):
                    raise ValueError("expected object")
                yield r
        else:
            reader = csv.DictReader(f, delimiter=layout.get("delimiter", ","), strict=True)
            cols = reader.fieldnames
            if not cols or len(set(cols)) != len(cols):
                raise ValueError("empty or repeated header")
            for r in reader:
                if None in r or None in r.values():
                    raise ValueError("uneven record")
                yield r


def scalar(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("flatten nested or Boolean fields explicitly")
    return value


def extract(src, layout, out):
    if not layout["keys"] or not layout["measurements"]:
        raise ValueError("require keys and measurements")
    cols = [m["value"] for m in layout["measurements"]]
    if len(set(cols)) != len(cols):
        raise ValueError("measurement repeated")
    tag = layout.get("table", src.name)
    n = 0
    with (out / "cells.csv").open("w", encoding="utf8", newline="") as dst, (
        out / "lineage.jsonl"
    ).open("w", encoding="utf8") as chain:
        w = csv.writer(dst)
        w.writerow(["source", "key", "metric", "value", "unit"])
        for n, r in enumerate(records(src, layout), 1):
            raw = [scalar(r[k]) for k in layout["keys"]]
            parts = [
                layout.get("aliases", {}).get(k, {}).get(v, v) for k, v in zip(layout["keys"], raw)
            ]
            key = (
                json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
                if all(v.strip() for v in parts) and all(v.strip() for v in raw)
                else ""
            )
            for spec in layout["measurements"]:
                col = spec["value"]

                def choose(k):
                    if (k in spec) == (k + "_column" in spec):
                        raise ValueError("choose literal or column for " + k)
                    return spec[k] if k in spec else scalar(r[spec[k + "_column"]])

                metric = choose("metric")
                unit = choose("unit")
                loc = json.dumps([tag, n, col], ensure_ascii=False, separators=(",", ":"))
                w.writerow([loc, key, metric, scalar(r[col]), unit])
                chain.write(
                    json.dumps(
                        dict(
                            source=loc,
                            raw_key=raw,
                            key=key,
                            null=r[col] is None,
                            row_id=r[layout["id"]] if "id" in layout else None,
                        ),
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    return n


def process(src, config, out):
    cfg = config_json(config)
    layout = cfg["layout"]
    out.mkdir(parents=True, exist_ok=False)
    src_hash = digest(src)
    count = extract(src, layout, out)
    run(out / "cells.csv", config, out / "audit")
    quality = config_json(out / "audit" / "quality.json")
    if quality["n"] != count * len(layout["measurements"]):
        raise ValueError("lost cells")
    if digest(src) != src_hash:
        raise ValueError("source changed during run")
    shutil.copyfile(src, out / "source.snapshot")
    for filename in ["table.py", "audit.py", "verify.py"]:
        shutil.copyfile(Path(__file__).with_name(filename), out / filename)
    report = dict(
        records=count,
        expected_cells=quality["n"],
        source_file=src.name,
        sha256=src_hash,
        lineage_sha256=digest(out / "lineage.jsonl"),
        table=layout.get("table", src.name),
    )
    (out / "manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    process(*map(Path, sys.argv[1:]))
