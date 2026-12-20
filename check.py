import csv, json, tempfile, subprocess, sys
import hashlib
from pathlib import Path

root = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as t:
    folder = Path(t)

    def run(name, src=root / "cells.csv", ok=True):
        out = folder / name
        p = subprocess.run(
            [sys.executable, str(root / "audit.py"), str(src), str(root / "rules.json"), str(out)],
            capture_output=True,
        )
        assert (p.returncode == 0) == ok, p.stderr
        return out

    def load(p):
        with p.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    a, b = run("a"), run("b")
    for f in a.iterdir():
        assert f.read_bytes() == (b / f.name).read_bytes()
    truth = {"p2:A1": "0", "p2:A3": "1.2"}
    assert {r["source"]: r["clean"] for r in load(a / "clean.csv")} == truth
    baseline = {}
    for r in load(root / "cells.csv"):
        try:
            baseline[r["source"]] = float(r["value"])
        except ValueError:
            pass
    assert len(baseline) == 9 and len(set(baseline) - set(truth)) == 7 and baseline["p2:A3"] == 1200
    q = json.loads((a / "quality.json").read_text(encoding="utf8"))
    assert q["actions"] == dict(keep=2, duplicate=1, hold=7, conflict=2)
    src = folder / "edge.csv"
    header = "source,key,metric,value,unit\n"
    src.write_text(header, encoding="utf8")
    assert not load(run("empty", src) / "ledger.csv")
    src.write_text(
        header
        + "1,A,dose,10,mg/L\n2,B,dose,NaN,mg/L\n3,,dose,1,mg/L\n4,C,x,1,mg/L\n5,D,dose,−1,mg/L\n",
        encoding="utf8",
    )
    assert [r["qc"] for r in load(run("edge", src) / "ledger.csv")] == [
        "ok",
        "parse_error",
        "missing_key",
        "unknown_metric",
        "below_min",
    ]
    for i, bad in enumerate([b"\xff", b"x,y\n", (header + "1,A,n,1,count\n" * 2).encode()]):
        src.write_bytes(bad)
        run("bad" + str(i), src, False)
    print(
        "PASS: example, baseline, replay, empty, five QC boundaries, encoding, header, duplicate locator"
    )

    def call(tool, *args, accept=True):
        p = subprocess.run(
            [sys.executable, "-B", str(root / tool), *map(str, args)], capture_output=True
        )
        assert (p.returncode == 0) == accept, p.stderr
        return p

    call("verify.py", a)
    wide = folder / "wide"
    call("table.py", root / "wide.csv", root / "wide.json", wide)
    audit = wide / "audit"
    call("verify.py", audit)
    report = json.loads((audit / "quality.json").read_text(encoding="utf8"))
    assert report["actions"] == dict(keep=8, duplicate=2, hold=6), report
    assert report["issues"] == dict(
        missing_key=2, sentinel=1, above_max=1, unknown_unit=1, below_min=1
    )
    assert [
        (json.loads(r["source"])[1:], r["clean"])
        for r in load(audit / "clean.csv")
        if r["metric"] == "percent"
    ] == [([1, "rate"], "12.500"), ([2, "rate"], "12.5")]
    assert all(json.loads(r["key"])[0].startswith("00") for r in load(audit / "clean.csv"))
    print(
        "PASS: wide 8 records x 2 measures, key alias, original ID, decimal comma, sentinel, percent scaling"
    )
    # Change a valid-looking result and recompute its file digest. Value audit must still fail.
    edited = audit / "clean.csv"
    original = edited.read_bytes()
    edited.write_bytes(original.replace(b"12.500", b"12.501"))

    def replace_hash():
        report["sha256"]["clean.csv"] = hashlib.sha256(edited.read_bytes()).hexdigest()
        (audit / "quality.json").write_text(json.dumps(report), encoding="utf8")

    replace_hash()
    assert b"clean projection" in call("verify.py", audit, accept=False).stderr
    edited.write_bytes(original)
    report["by_metric"]["percent"]["actions"]["keep"] += 1
    replace_hash()
    assert b"actions" in call("verify.py", audit, accept=False).stderr
    print("PASS: caught altered value despite refreshed digest, caught wrong per-metric count")
    layout = {
        "format": "json",
        "path": ["rows"],
        "keys": ["id"],
        "measurements": [{"metric_column": "field", "unit_column": "u", "value": "v"}],
    }
    data = folder / "long.json"
    cfg = folder / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "layout": layout,
                "metrics": {
                    "temperature": {
                        "target": "K",
                        "units": {"C": ["1", "273.15"]},
                        "min": "0",
                        "open_min": True,
                    },
                    "empty": {"target": "n", "units": {"n": ["1", "0"]}},
                },
            }
        ),
        encoding="utf8",
    )
    data.write_text(
        json.dumps(
            {
                "rows": [
                    dict(id="A", field="temperature", v="-273.15", u="C"),
                    dict(id="B", field="temperature", v=0, u="C"),
                    dict(id="B", field="empty", v=None, u="n"),
                    dict(id="A", field="empty", v=" ", u="n"),
                ]
            }
        ),
        encoding="utf8",
    )
    long = folder / "long"
    call("table.py", data, cfg, long)
    call("verify.py", long / "audit")
    assert [r["clean"] for r in load(long / "audit" / "clean.csv")] == ["273.15"]
    assert (
        json.loads((long / "audit" / "quality.json").read_text(encoding="utf8"))["by_metric"][
            "empty"
        ]["raw_blank_rate"]
        == 1
    )
    assert json.loads((long / "lineage.jsonl").read_text(encoding="utf8").splitlines()[2])["null"]
    print("PASS: JSON long records, affine offset, open bound, all-missing column, null lineage")
