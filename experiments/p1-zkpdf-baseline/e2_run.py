#!/usr/bin/env python3
"""E2: reproduce zkPDF's headline numbers with its own binaries, local CPU prover only.

The claim (page, offset, substring) of every document comes from claims.csv, which is built from
zkPDF's own extractor (see e3_claims.py) - never the CLI default, which only holds for one sample.
A row is `valid_claim=1` only when the run proves the positive claim: exit code 0,
substring_matches=1 and guest_ok=1. Documents that zkPDF cannot verify are listed in claims.csv as
`unsupported` and are not re-run.

Modes (3 repetitions unless stated):
  execute        : `zkpdf --execute` (cycle count), 5 reps      -- pristine tree
  core           : `zkpdf --prove`   (SP1 core proof)           -- pristine tree
  groth16        : `evm --system groth16`                       -- pristine tree (SP1's default
                   wrap runs gnark through Docker; fails without a reachable daemon, 1 rep)
  groth16-native : `evm --system groth16`                       -- vendor/zkpdf-e2-native = same
                   commit + e2-native-gnark.patch (host-only change, guest ELF unchanged)
Every run goes through `/usr/bin/time -v`; rows are appended to results/raw/e2-zkpdf/e2-zkpdf.csv
after each run (resumable: runs already recorded with exit code 0 are skipped). Prove modes refuse
to run unless a valid execute row for the same claim exists.

The queue pauses between runs while results/raw/e2-zkpdf/PAUSE exists.

Usage (after `source experiments/p1-zkpdf-baseline/env.sh`):
  .venv/bin/python experiments/p1-zkpdf-baseline/e2_run.py [--modes execute,core,groth16-native] [--docs a,b] [--plan]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from common import (  # noqa: E402
    PHASE,
    RAW,
    ZKPDF_COMMIT,
    git_commit,
    host_info,
    log,
    prover_env,
    read_rows,
    rows_for,
    run_timed,
    sha256_file,
    toolchain_versions,
    write_rows,
)

SAMPLES = HERE / "vendor" / "zkpdf" / "pdf-utils" / "sample-pdfs"
CLAIMS = HERE / "claims.csv"
OUT = RAW / "e2-zkpdf"
CSV = OUT / "e2-zkpdf.csv"
GROTH16_ARTIFACT = Path.home() / ".sp1" / "circuits" / "groth16" / "v5.0.0" / "groth16_pk.bin"
SYSTEM = "zkPDF"

TREES = {"pristine": HERE / "vendor" / "zkpdf", "native-gnark": HERE / "vendor" / "zkpdf-e2-native"}
MODES = {
    "execute": ("pristine", "zkpdf", ["--execute"]),
    "core": ("pristine", "zkpdf", ["--prove"]),
    "groth16": ("pristine", "evm", ["--system", "groth16"]),
    "groth16-native": ("native-gnark", "evm", ["--system", "groth16"]),
}
REPS = {"execute": 5, "core": 3, "groth16": 1, "groth16-native": 1}
SPANS = ("prove_core", "compress", "shrink", "wrap_bn254", "wrap_groth16_bn254", "groth16")
ELFS = {tree: (path / "circuits" / "target" / "elf-compilation" / "riscv32im-succinct-zkvm-elf"
               / "release" / "zkpdf-program") for tree, path in TREES.items()}
_ELF_SHA: dict[str, str] = {}
ALL_DOCS = ["digitally_signed", "GST-certificate", "pades_signed",
            "ecdsa256_signed", "ecdsa384_signed", "ecdsa512_signed"]


def circuits(mode: str) -> Path:
    return TREES[MODES[mode][0]] / "circuits"


def elf_sha(tree: str) -> str:
    """sha256 of the guest ELF that the binary of that tree embeds (toolchain rule)."""
    if tree not in _ELF_SHA:
        p = ELFS[tree]
        if not p.exists():
            sys.exit(f"guest ELF missing at {p}")
        _ELF_SHA[tree] = sha256_file(p)
    return _ELF_SHA[tree]


def load_claims() -> dict:
    if not CLAIMS.exists():
        sys.exit(f"{CLAIMS} missing; run e3_claims.py first")
    return {r["doc"]: r for r in csv.DictReader(open(CLAIMS, newline=""))}


def doc_config(name: str, mode: str, claim: dict) -> dict:
    path = SAMPLES / f"{name}.pdf"
    tree = MODES[mode][0]
    return {
        "build": tree,
        "elf_sha256": elf_sha(tree),
        "host_patch": "e2-native-gnark.patch" if tree == "native-gnark" else None,
        "bytes": path.stat().st_size,
        "claim_source": "claims.csv",
        "doc": name,
        "mode": mode,
        "offset": int(claim["offset"]),
        "page": int(claim["page"]),
        "pdf_sha256": sha256_file(path),
        "substring": claim["substring"],
        "threads": "all (rayon default)",
        "zkpdf_commit": ZKPDF_COMMIT,
    }


def parse_execute(stdout: str) -> dict:
    res = {}
    m = re.search(r"Number of cycles: (\d+)", stdout)
    if m:
        res["cycles"] = int(m.group(1))
    m = re.search(r"Substring matches: (true|false)", stdout)
    if m:
        res["substring_matches"] = int(m.group(1) == "true")
    m = re.search(r"Message digest hash: 0x([0-9a-f]+)", stdout)
    if m:
        # The guest returns an all-zero "failure" output when signature verification or text
        # extraction fails (circuits/program/src/main.rs): a zero digest means "rejected".
        res["guest_ok"] = int(int(m.group(1), 16) != 0)
    return res


def parse_span(text: str, span: str) -> float | None:
    """Duration of a tracing span from RUST_LOG=info output, e.g. `prove_core: close time.busy=613s`."""
    m = re.search(rf"(?<![A-Za-z0-9_]){re.escape(span)}: close time\.busy=([\d.]+)(ms|s|µs)", text)
    if not m:
        return None
    v = float(m.group(1))
    return v / 1000.0 if m.group(2) == "ms" else (v / 1e6 if m.group(2) == "µs" else v)


def metrics_for(mode: str, pdf: Path, r: dict) -> list[tuple[str, float, str]]:
    m: list[tuple[str, float, str]] = [("exit_code", r["exit_code"], "code")]
    if "wall_s" not in r:
        return m
    m += [
        ("wall_s", r["wall_s"], "s"),
        ("user_s", r["user_s"], "s"),
        ("sys_s", r["sys_s"], "s"),
        ("max_rss_kb", r["max_rss_kb"], "kB"),
        ("pct_cpu", r["pct_cpu"], "percent"),
    ]
    if r["exit_code"] != 0:
        return m
    if mode == "execute":
        for k, v in parse_execute(r["stdout"]).items():
            m.append((k, v, "count"))
            if k == "cycles":
                m.append(("cycles_per_byte", v / pdf.stat().st_size, "cycles/B"))
    elif mode == "core":
        m.append(("verified", int("Successfully verified proof!" in r["stdout"]), "bool"))
    if mode in ("groth16", "groth16-native"):
        m.append(("substring_matches", int("Substring matches: true" in r["stdout"]), "count"))
    if mode in ("core", "groth16", "groth16-native"):
        text = r["stdout"] + r["stderr"]
        for span in SPANS:
            busy = parse_span(text, span)
            if busy is not None:
                m.append((f"{span}_busy_s", busy, "s"))
    if mode in ("groth16", "groth16-native"):
        fixture = circuits(mode) / "contracts" / "src" / "fixtures" / "groth16-fixture.json"
        if fixture.exists():
            fx = json.loads(fixture.read_text())
            m += [
                ("proof_bytes", (len(fx["proof"]) - 2) // 2, "B"),
                ("public_values_bytes", (len(fx["public_values"]) - 2) // 2, "B"),
            ]
    return m


def valid_execute_claims() -> set:
    """(doc, page, offset, substring) of execute rows that proved the positive claim."""
    ok = set()
    for r in read_rows(CSV):
        if r["metric"] == "exit_code" and r.get("valid_claim") == "1":
            c = json.loads(r["config"])
            if c["mode"] == "execute":
                ok.add((c["doc"], c["page"], c["offset"], c["substring"]))
    return ok


def run_one(doc: str, mode: str, rep: int, meta: dict, env: dict, claim: dict, claim_ok: bool) -> None:
    pdf = SAMPLES / f"{doc}.pdf"
    _tree, binary, args = MODES[mode]
    cmd = [str(circuits(mode) / "target" / "release" / binary), *args, "--pdf-path", str(pdf),
           "--page", str(claim["page"]), "--offset", str(claim["offset"]),
           "--substring", claim["substring"]]
    run_env = dict(env)
    if mode != "execute":
        run_env["RUST_LOG"] = "info"
    stem = OUT / "logs" / f"{doc}__{mode}__rep{rep}"
    log(f"start {doc} {mode} rep{rep} substring={claim['substring'][:40]!r}")
    r = run_timed(cmd, circuits(mode) / "script", run_env, stem)
    metrics = metrics_for(mode, pdf, r)
    got = {k: v for k, v, _u in metrics}
    if mode == "execute":
        valid = int(r["exit_code"] == 0 and got.get("substring_matches") == 1 and got.get("guest_ok") == 1)
    else:
        # Same stdin as the verified execute run; the guest's claim check is deterministic.
        valid = int(claim_ok and r["exit_code"] == 0)
    log(f"done  {doc} {mode} rep{rep} exit={r['exit_code']} wall={r.get('wall_s', -1):.1f}s "
        f"valid_claim={valid} load1 {r['load_start']['loadavg1']}->{r['load_end']['loadavg1']}")
    write_rows(
        CSV,
        rows_for({**meta, "timestamp": r["timestamp"]}, doc_config(doc, mode, claim), rep, metrics,
                 {"start": r["load_start"], "end": r["load_end"]}, valid_claim=valid),
    )


def wait_while_paused() -> None:
    warned = False
    while (OUT / "PAUSE").exists():
        if not warned:
            log("PAUSE file present; waiting")
            warned = True
        time.sleep(15)
    if warned:
        log("resuming")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modes", default="execute,core,groth16-native")
    ap.add_argument("--docs", default=",".join(ALL_DOCS))
    ap.add_argument("--reps-execute", type=int, default=REPS["execute"])
    ap.add_argument("--reps-core", type=int, default=REPS["core"])
    ap.add_argument("--reps-groth16", type=int, default=REPS["groth16"])
    ap.add_argument("--reps-groth16-native", type=int, default=REPS["groth16-native"])
    ap.add_argument("--plan", action="store_true", help="print the queue and exit")
    args = ap.parse_args()

    env = prover_env()
    claims = load_claims()
    modes = [m for m in args.modes.split(",") if m]
    for m in modes:
        if m not in MODES:
            sys.exit(f"unknown mode {m}")
        if not (circuits(m) / "target" / "release" / MODES[m][1]).exists():
            sys.exit(f"{circuits(m) / 'target/release' / MODES[m][1]} missing; build first")
    if any(m.startswith("groth16") for m in modes) and not GROTH16_ARTIFACT.exists():
        sys.exit(f"Groth16 circuit artifact missing at {GROTH16_ARTIFACT}; run fetch_groth16_artifact.sh")
    assert env["SP1_PROVER"] == "cpu" and "NETWORK_PRIVATE_KEY" not in env

    ok_exec = valid_execute_claims()
    reps = {"execute": args.reps_execute, "core": args.reps_core, "groth16": args.reps_groth16,
            "groth16-native": args.reps_groth16_native}
    ok = set()
    for r in read_rows(CSV):
        if r["metric"] == "exit_code" and float(r["value"]) == 0:
            c = json.loads(r["config"])
            # include the claim provenance: rows written before the valid-claim fix used the CLI
            # default substring and must not mask reruns with the per-document claim
            ok.add((c["doc"], c["mode"], int(r["repetition"]), c.get("page"), c.get("offset"),
                    c.get("substring"), c.get("claim_source")))

    queue, skipped = [], []
    for mode in modes:
        for d in args.docs.split(","):
            claim = claims.get(d)
            if claim is None:
                sys.exit(f"{d}: no row in claims.csv")
            if claim["status"] != "supported":
                skipped.append((d, mode, f"claims.csv status={claim['status']}: {claim['note']}"))
                continue
            if mode != "execute" and (d, int(claim["page"]), int(claim["offset"]), claim["substring"]) not in ok_exec:
                skipped.append((d, mode, "no valid execute row for this claim (run --modes execute first)"))
                continue
            for rep in range(1, reps[mode] + 1):
                if (d, mode, rep, int(claim["page"]), int(claim["offset"]), claim["substring"],
                        "claims.csv") not in ok:
                    queue.append((d, mode, rep, claim))
    log(f"queue: {len(queue)} runs ({len(ok)} recorded ok, {len(skipped)} skipped)")
    for d, mode, rep, claim in queue:
        log(f"  {d} {mode} rep{rep} page={claim['page']} offset={claim['offset']} "
            f"substring={claim['substring'][:50]!r}")
    for d, mode, why in skipped:
        log(f"  SKIP {d} {mode}: {why}")
    if args.plan or not queue:
        if skipped:
            sys.exit(2)
        return

    host = host_info()
    meta = {**host, "phase": PHASE, "timestamp": "", "git_commit": git_commit(),
            "toolchain_versions": toolchain_versions(), "system": SYSTEM}
    for d, mode, rep, claim in queue:
        wait_while_paused()
        claim_ok = (d, int(claim["page"]), int(claim["offset"]), claim["substring"]) in ok_exec
        run_one(d, mode, rep, meta, env, claim, claim_ok)
    log("queue finished")
    if skipped:
        sys.exit(2)


if __name__ == "__main__":
    main()
