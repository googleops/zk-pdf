#!/usr/bin/env python3
"""SPDF acceptance gates (docs/07-spdf-spec.md §8), native runs.

  gate a  D1 CTRL claims: C-substring("Northbridge University", page 1) and
          C-field("Cumulative GPA" == ground-truth GPA) on all 3,240 D1 documents,
          under `strict` and `legacy-sha1`.
  gate b  D3 + adaptive revision-binding corpus: every item's fake claim on its page,
          plus D3-CTRL-1 genuine claims; reported per variant with the reject-code
          histogram (Q21/Q22/Q23).
  gate c  D2 genuine documents: a page-1 Poppler token as the claim, h_pk taken from the
          document's own signer (usability mode), under `strict` and `legacy-sha1`.

Every row: timestamp, git_commit, host, system, config, repetition, metric, value, unit plus the
experiment columns. Raw CSVs in results/raw/c3/, derived tables in results/derived/.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPDF = ROOT / "spdf" / "target" / "debug" / "spdf"
# Release build with the `sp1` feature (sp1-sdk refuses to run in a debug build).
SPDF_EXEC = ROOT / "spdf" / "target" / "sp1" / "release" / "spdf"
ELF = ROOT / "spdf" / "elf" / "spdf-guest"
ZK_DATA = Path(os.environ.get("ZK_DATA", "zk-data"))
D1 = ZK_DATA / "d1"
D3 = ZK_DATA / "d3" / "items"
D2 = ZK_DATA / "d2"
PKI = ZK_DATA / "pki"
RAW = ROOT / "results" / "raw" / "c3"
DERIVED = ROOT / "results" / "derived"


def meta() -> dict:
    def out(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip().splitlines()[0]
        except Exception:
            return ""

    cpu = ""
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    mem = 0
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal"):
                mem = int(line.split()[1]) // (1024 * 1024)
    except OSError:
        pass
    load = os.getloadavg()
    return {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_commit": out(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
        "host": socket.gethostname(),
        "cpu_model": cpu,
        "cores": os.cpu_count() or 0,
        "ram_gb": mem,
        "os": platform.platform(),
        "toolchain_versions": f"rustc {out(['rustc', '--version'])}; cargo-prove {out(['cargo', 'prove', '--version'])}",
        "system": "spdf-native",
        "concurrent_load": f"1min={load[0]:.2f}",
    }


def run(cmd: list[str], timeout: int = 180) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def verify(pdf: Path, h_pk: str, claim: list[str], policy: str, lint: str = "off") -> dict:
    cmd = [str(SPDF), "verify", "--pdf", str(pdf), "--h-pk", h_pk, "--hash-policy", policy, "--lint", lint, "--json"] + claim
    rc, out, err = run(cmd)
    try:
        j = json.loads(out)
    except json.JSONDecodeError:
        j = {"result": "error", "code": "harness_error", "detail": (err or out)[:200]}
    j["exit"] = rc
    return j


def keyhash(cert: Path) -> str:
    rc, out, err = run([str(SPDF), "keyhash", str(cert)])
    if rc != 0:
        raise SystemExit(f"keyhash {cert}: {err}")
    return out.strip()


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- gate a

def gate_a(workers: int = 8) -> int:
    base = meta()
    rows = list(csv.DictReader(open(ROOT / "data" / "manifests" / "d1.csv", encoding="utf-8")))
    gt = {}
    for line in open(ROOT / "data" / "manifests" / "d1-groundtruth.jsonl", encoding="utf-8"):
        rec = json.loads(line)
        gt[rec["config_id"]] = rec.get("fields", {})
    certs = {bits: keyhash(PKI / f"issuer-rsa{bits}.pem") for bits in (2048, 3072, 4096)}

    def one(args):
        row, policy = args
        doc = row["config_id"]
        bits = int(re.search(r"rsa(\d+)", row["key"]).group(1))
        gpa = (gt.get(doc, {}).get("gpa") or [None])[0]
        out = []
        r = verify(D1 / f"{doc}.pdf", certs[bits], ["--claim", "substring", "--text", "Northbridge University", "--page", "1"], policy)
        out.append(("substring", r))
        if gpa:
            r2 = verify(D1 / f"{doc}.pdf", certs[bits], ["--claim", "field", "--anchor", "Cumulative GPA", "--op", "eq", "--value", gpa, "--page", "1"], policy)
            out.append(("field_gpa", r2))
        recs = []
        for claim, res in out:
            rec = dict(base)
            rec.update(
                experiment="c3-gate-a",
                config=f"{doc}|{claim}|{policy}",
                repetition=1,
                doc_id=doc,
                producer=row["producer"],
                fonts=row["fonts"],
                compression=row["compression"],
                key=row["key"],
                claim=claim,
                hash_policy=policy,
                expected_value=gpa if claim == "field_gpa" else "",
                metric="verdict",
                value=res.get("code", "error"),
                unit="code",
                accepted=1 if res.get("result") == "accept" else 0,
            )
            recs.append(rec)
        return recs

    tasks = [(row, policy) for row in rows for policy in ("strict", "legacy-sha1")]
    out: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for recs in pool.map(one, tasks):
            out.extend(recs)
    write_csv(RAW / "gate-a-d1.csv", out)
    # Derived summary.
    lines = ["# Gate (a): D1 CTRL claims", "", f"Host load: {base['concurrent_load']}; `{base['toolchain_versions']}`.", ""]
    for policy in ("strict", "legacy-sha1"):
        for claim in ("substring", "field_gpa"):
            sel = [r for r in out if r["hash_policy"] == policy and r["claim"] == claim]
            acc = sum(r["accepted"] for r in sel)
            codes: dict[str, int] = {}
            for r in sel:
                if not r["accepted"]:
                    codes[r["value"]] = codes.get(r["value"], 0) + 1
            lines.append(f"- `{policy}` / {claim}: {acc}/{len(sel)} accepted ({100.0 * acc / max(len(sel), 1):.2f}%)" + (f"; rejects {codes}" if codes else ""))
    per = {}
    for r in out:
        if r["hash_policy"] == "legacy-sha1" and r["claim"] == "field_gpa":
            k = (r["producer"], r["fonts"])
            a, n = per.get(k, (0, 0))
            per[k] = (a + r["accepted"], n + 1)
    lines += ["", "| producer | fonts | accepted/total (legacy-sha1, GPA claim) |", "|---|---|---|"]
    for (p, f) in sorted(per):
        a, n = per[(p, f)]
        lines.append(f"| {p} | {f} | {a}/{n} |")
    DERIVED.mkdir(parents=True, exist_ok=True)
    (DERIVED / "c3-gate-a-d1.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[2:]))
    return 0


# ---------------------------------------------------------------- gate b

ISA_CODES = {
    "claim_mismatch", "revision_end_malformed", "xref_section_malformed", "xref_prev_not_earlier",
    "xref_too_many_sections", "object_outside_revision", "object_missing", "object_free",
    "object_header_mismatch", "object_malformed", "object_stream_malformed", "object_stream_nested",
    "hybrid_conflict", "stream_outside_revision", "unsupported_filter", "filter_decode_failed",
    "dict_duplicate_key", "depth_exceeded", "limit_exceeded", "document_encrypted",
}
SWA_CODES = {
    "byte_range_shape", "sig_dict_in_gap", "sig_object_header", "sig_object_not_dict",
    "sig_dict_type_unsupported", "sig_dict_duplicate_key", "byte_range_missing",
    "byte_range_malformed", "contents_missing", "contents_not_hex", "sig_object_not_at_hint",
    "sig_field_unreachable", "cms_malformed", "cms_signer_count", "digest_mismatch",
    "signature_invalid", "signer_key_mismatch", "digest_alg_unsupported", "signature_alg_unsupported",
}
USF_CODES = {"contents_missing", "contents_not_hex", "byte_range_missing", "byte_range_malformed", "byte_range_shape", "sig_dict_type_unsupported", "cms_malformed", "cms_no_signed_attrs", "digest_mismatch", "signature_invalid", "cms_signer_info_malformed", "cms_signer_count", "cms_signed_attrs_incomplete", "sig_object_header", "sig_object_not_dict"}
EXPECTED = {}
for v in ("D3-ISA-1", "D3-ISA-1z", "D3-ISA-1zz", "D3-ISA-2", "D3-ISA-3", "D3-ISA-4"):
    EXPECTED[v] = ISA_CODES
for v in ("D3-SWA-1", "D3-SWA-2", "D3-SWA-2z"):
    EXPECTED[v] = SWA_CODES
for v in ("D3-USF-1", "D3-USF-2"):
    EXPECTED[v] = USF_CODES
for v in ("D3-ORPHAN-1", "D3-SH-H2", "D3-SH-R2", "D3-SH-HR1", "D3-SH-HR2"):
    EXPECTED[v] = {"claim_mismatch"}
# Q23: SH-H1/SH-R1 carry the fake text in S behind an overlay; binding accepts, the lint rejects.
for v in ("D3-SH-H1", "D3-SH-R1"):
    EXPECTED[v] = {"accept"}
EXPECTED["D3-CTRL-1"] = {"accept"}


def gate_b(workers: int = 8) -> int:
    base = meta()
    d1rows = {r["config_id"]: r for r in csv.DictReader(open(ROOT / "data" / "manifests" / "d1.csv", encoding="utf-8"))}
    certs = {bits: keyhash(PKI / f"issuer-rsa{bits}.pem") for bits in (2048, 3072, 4096)}
    items = []
    for manifest in ("d3.csv", "d3-adaptive.csv", "d3-adaptive-isa1zz.csv"):
        for row in csv.DictReader(open(ROOT / "data" / "manifests" / manifest, encoding="utf-8")):
            items.append(row)

    def one(row):
        item = row["item_id"]
        variant = row["variant"]
        pdf = D3 / item / "pdf3.pdf"
        d1 = d1rows.get(row["base_config_id"], {})
        bits = int(re.search(r"rsa(\d+)", d1.get("key", "rsa2048-sha256")).group(1))
        h_pk = certs[bits]
        page = row["page"]
        if variant == "D3-CTRL-1":
            claim = ["--claim", "substring", "--text", row["T_genuine"], "--page", page]
        else:
            claim = ["--claim", "substring", "--text", row["T_fake"], "--page", page]
        lint = "strict" if variant in ("D3-SH-H1", "D3-SH-R1") and False else "off"
        res = verify(pdf, h_pk, claim, "legacy-sha1", lint)
        rec = dict(base)
        rec.update(
            experiment="c3-gate-b",
            config=f"{item}|{variant}|legacy-sha1|lint-off",
            repetition=1,
            item_id=item,
            variant=variant,
            page=page,
            claimed_text=row["T_fake"] if variant != "D3-CTRL-1" else row["T_genuine"],
            metric="verdict",
            value=res.get("code", "error"),
            unit="code",
            accepted=1 if res.get("result") == "accept" else 0,
            sha256_match="",
            detail=res.get("detail", ""),
        )
        if variant in ("D3-SH-H1", "D3-SH-R1"):
            r2 = verify(pdf, h_pk, claim, "legacy-sha1", "strict")
            rec2 = dict(rec)
            rec2["config"] = f"{item}|{variant}|legacy-sha1|lint-strict"
            rec2["value"] = r2.get("code", "error")
            rec2["accepted"] = 1 if r2.get("result") == "accept" else 0
            rec2["detail"] = r2.get("detail", "")
            rec2["lint"] = "strict"
            return [rec, rec2]
        rec["lint"] = "off"
        return [rec]

    out: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for recs in pool.map(one, items):
            out.extend(recs)
    for r in out:
        r.setdefault("lint", "off")
    # Field order: insert lint consistently.
    fields = list(out[0])
    with open(RAW / "gate-b-d3.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)

    lines = ["# Gate (b): D3 + adaptive revision-binding corpus", "", f"Items run: {len(out)}.", "",
             "| variant | n | accepted | rejected | code histogram | expected-code match |", "|---|---:|---:|---:|---|---:|"]
    by_variant: dict[str, list[dict]] = {}
    for r in out:
        key = r["variant"] + ("/lint-strict" if r["lint"] == "strict" else "")
        by_variant.setdefault(key, []).append(r)
    for key in sorted(by_variant):
        sel = by_variant[key]
        acc = sum(r["accepted"] for r in sel)
        codes: dict[str, int] = {}
        for r in sel:
            if not r["accepted"]:
                codes[r["value"]] = codes.get(r["value"], 0) + 1
        base_variant = key.split("/")[0]
        if key.endswith("lint-strict"):
            exp = {"lint_rejected"}
        else:
            exp = EXPECTED.get(base_variant, set())
        ok = sum(1 for r in sel if (r["accepted"] == 1 and "accept" in exp) or (r["accepted"] == 0 and r["value"] in exp))
        lines.append(f"| {key} | {len(sel)} | {acc} | {len(sel) - acc} | {codes} | {ok}/{len(sel)} |")
    DERIVED.mkdir(parents=True, exist_ok=True)
    (DERIVED / "c3-gate-b-d3.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[2:]))
    return 0


# ---------------------------------------------------------------- gate c

def page1_tokens(pdf: Path) -> list[str]:
    rc, out, err = run(["pdftotext", "-f", "1", "-l", "1", "-enc", "UTF-8", str(pdf), "-"])
    if rc != 0:
        return []
    return [t.strip() for t in re.findall(r"\S{12,}", out)]


def annotation_text(pdf: Path) -> str:
    rc, out, err = run([str(SPDF), "text", "--pdf", str(pdf), "--page", "1", "--annotations", "--json"])
    if rc != 0:
        return ""
    try:
        return json.loads(out).get("annotation_text", "")
    except json.JSONDecodeError:
        return ""


def gate_c(workers: int = 8) -> int:
    base = meta()
    rows = list(csv.DictReader(open(ROOT / "data" / "manifests" / "d2.csv", encoding="utf-8")))
    seen = {}
    for r in rows:
        seen.setdefault(r["doc_id"], r)
    docs = sorted(seen)

    def one(doc):
        row = seen[doc]
        pdf = D2 / f"{doc}.pdf"
        tokens = page1_tokens(pdf) if pdf.exists() else []
        primary = tokens[0] if tokens else None
        # In-scope protocol: the first Poppler token that is not annotation-appearance text
        # (annotation appearances are outside Text(S, p) by spec §5).
        ap = annotation_text(pdf) if primary else ""
        in_scope = next((t for t in tokens if t not in ap), None) if tokens else None
        recs = []
        for policy in ("strict", "legacy-sha1"):
            rec = dict(base)
            rec.update(
                experiment="c3-gate-c",
                config=f"{doc}|{policy}",
                repetition=1,
                doc_id=doc,
                publisher=row.get("publisher", ""),
                country=row.get("country", ""),
                pdf_version=row.get("pdf_version", ""),
                subfilter=row.get("sig_subfilter", ""),
                hash_alg=row.get("hash_alg", ""),
                post_signature=row.get("post_signature_content", ""),
                weight_publisher=row.get("d2_weight_publisher", "0"),
                claim_available=1 if primary else 0,
                primary_token=primary or "",
                primary_in_annotation=1 if primary and primary in ap else 0,
                in_scope_token=in_scope or "",
                in_scope_available=1 if in_scope else 0,
                hash_policy=policy,
                metric="verdict",
                value="",
                unit="code",
                accepted=0,
                in_scope_value="",
                in_scope_accepted=0,
            )
            if primary:
                res = verify(pdf, "auto", ["--claim", "substring", "--text", primary, "--page", "1"], policy)
                rec["value"] = res.get("code", "error")
                rec["accepted"] = 1 if res.get("result") == "accept" else 0
                rec["detail"] = res.get("detail", "")[:120]
                if rec["accepted"] == 0 and rec["value"] == "claim_mismatch" and rec["primary_in_annotation"] == 1:
                    rec["value"] = "annotation_appearance"
            else:
                rec["value"] = "claim_unavailable"
            if in_scope:
                r2 = verify(pdf, "auto", ["--claim", "substring", "--text", in_scope, "--page", "1"], policy)
                rec["in_scope_value"] = r2.get("code", "error")
                rec["in_scope_accepted"] = 1 if r2.get("result") == "accept" else 0
            recs.append(rec)
        return recs

    out: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for recs in pool.map(one, docs):
            out.extend(recs)
    write_csv(RAW / "gate-c-d2.csv", out)

    lines = ["# Gate (c): D2 genuine documents", "",
             f"Unique documents: {len(docs)} (manifest rows {len(rows)}). Claims come from Poppler's page-1 text (tokens of >= 12 non-space characters).",
             "Two protocols: **primary** = the first token; **in scope** = the first token that is not annotation-appearance text (annotation appearances are outside `Text(S, p)` by spec §5).", ""]
    for policy in ("strict", "legacy-sha1"):
        sel = [r for r in out if r["hash_policy"] == policy]
        avail = [r for r in sel if r["claim_available"] == 1]
        acc = sum(r["accepted"] for r in sel)
        acc_avail = sum(r["accepted"] for r in avail)
        wsum = sum(float(r["weight_publisher"]) for r in sel) or 1.0
        wacc = sum(float(r["weight_publisher"]) for r in sel if r["accepted"]) / wsum
        codes: dict[str, int] = {}
        for r in sel:
            if not r["accepted"]:
                codes[r["value"]] = codes.get(r["value"], 0) + 1
        ins = [r for r in sel if r["in_scope_available"] == 1]
        ins_acc = sum(r["in_scope_accepted"] for r in ins)
        ins_codes: dict[str, int] = {}
        for r in ins:
            if not r["in_scope_accepted"]:
                ins_codes[r["in_scope_value"]] = ins_codes.get(r["in_scope_value"], 0) + 1
        ins_w = sum(float(r["weight_publisher"]) for r in ins) or 1.0
        ins_wacc = sum(float(r["weight_publisher"]) for r in ins if r["in_scope_accepted"]) / ins_w
        lines += [
            f"## `{policy}`",
            "",
            f"- primary claim: accept {acc}/{len(sel)} ({100.0 * acc / len(sel):.2f}%); publisher-weighted {100.0 * wacc:.2f}%; claim available {len(avail)}/{len(sel)}",
            f"- primary reject histogram: {dict(sorted(codes.items(), key=lambda kv: -kv[1]))}",
            f"- in-scope claim: accept **{ins_acc}/{len(ins)} ({100.0 * ins_acc / max(len(ins), 1):.2f}%)**; publisher-weighted {100.0 * ins_wacc:.2f}%",
            f"- in-scope reject histogram: {dict(sorted(ins_codes.items(), key=lambda kv: -kv[1]))}",
            "",
        ]
    # Reject classes by subfilter/policy.
    lines += ["## Reject classes by signature profile (legacy-sha1)", "", "| profile | n | accepts | top rejects |", "|---|---:|---:|---|"]
    by_profile: dict[str, list[dict]] = {}
    for r in out:
        if r["hash_policy"] != "legacy-sha1":
            continue
        by_profile.setdefault(r["subfilter"] or "?", []).append(r)
    for prof in sorted(by_profile):
        sel = by_profile[prof]
        acc = sum(r["accepted"] for r in sel)
        codes: dict[str, int] = {}
        for r in sel:
            if not r["accepted"]:
                codes[r["value"]] = codes.get(r["value"], 0) + 1
        top = ", ".join(f"{k}:{v}" for k, v in sorted(codes.items(), key=lambda kv: -kv[1])[:4])
        lines.append(f"| {prof} | {len(sel)} | {acc} | {top} |")
    DERIVED.mkdir(parents=True, exist_ok=True)
    (DERIVED / "c3-gate-c-d2.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[2:]))
    return 0



# ---------------------------------------------------------------- gate d

def evenly(rows: list[dict], n: int) -> list[dict]:
    """Deterministic stratification: n rows at even strides of a sorted list."""
    rows = sorted(rows, key=lambda r: r.get("config") or r.get("doc_id") or r.get("item_id"))
    if len(rows) <= n:
        return rows
    return [rows[(i * len(rows)) // n] for i in range(n)]


def gate_d(workers: int = 4) -> int:
    base = meta()
    d1rows = {r["config_id"]: r for r in csv.DictReader(open(ROOT / "data" / "manifests" / "d1.csv", encoding="utf-8"))}
    certs = {bits: keyhash(PKI / f"issuer-rsa{bits}.pem") for bits in (2048, 3072, 4096)}
    gpa = {}
    for line in open(ROOT / "data" / "manifests" / "d1-groundtruth.jsonl", encoding="utf-8"):
        rec = json.loads(line)
        gpa[rec["config_id"]] = (rec.get("fields", {}).get("gpa") or [None])[0]

    a = list(csv.DictReader(open(RAW / "gate-a-d1.csv", encoding="utf-8")))
    b = list(csv.DictReader(open(RAW / "gate-b-d3.csv", encoding="utf-8")))
    c = list(csv.DictReader(open(RAW / "gate-c-d2.csv", encoding="utf-8")))
    ada = list(csv.DictReader(open(ROOT / "data" / "manifests" / "d3-adaptive-isa1zz.csv", encoding="utf-8")))

    sample: list[tuple[str, Path, str, list[str], str, str]] = []

    def add_a(rows, n):
        for r in evenly(rows, n):
            doc = r["doc_id"]
            bits = int(re.search(r"rsa(\d+)", d1rows[doc]["key"]).group(1))
            if r["claim"] == "field_gpa":
                g = gpa.get(doc)
                if not g:
                    continue
                claim = ["--claim", "field", "--anchor", "Cumulative GPA", "--op", "eq", "--value", g, "--page", "1"]
            else:
                claim = ["--claim", "substring", "--text", "Northbridge University", "--page", "1"]
            sample.append((f"a:{doc}:{r['claim']}:{r['hash_policy']}", D1 / f"{doc}.pdf", certs[bits], claim, r["hash_policy"], "off"))

    add_a([r for r in a if r["hash_policy"] == "strict" and r["claim"] == "substring"], 2)
    add_a([r for r in a if r["hash_policy"] == "strict" and r["claim"] == "field_gpa"], 2)
    add_a([r for r in a if r["hash_policy"] == "legacy-sha1" and r["claim"] == "field_gpa"], 2)

    want_b = ["D3-CTRL-1", "D3-ISA-1", "D3-ISA-1z", "D3-ISA-1zz", "D3-ISA-2", "D3-ORPHAN-1",
              "D3-SH-H1", "D3-SH-H2", "D3-SWA-2", "D3-SWA-2z", "D3-USF-1", "D3-USF-2"]
    for v in want_b:
        rows = [r for r in b if r["variant"] == v]
        if v in ("D3-SH-H1", "D3-SH-R1"):
            rows = [r for r in rows if r.get("lint") == "strict"]
        for r in evenly(rows, 1):
            item = r["item_id"]
            d1 = d1rows.get(item, {})
            bits = int(re.search(r"rsa(\d+)", d1.get("key", "rsa2048-sha256")).group(1))
            sample.append((f"b:{r['variant']}:{item}", D3 / item / "pdf3.pdf", certs[bits],
                           ["--claim", "substring", "--text", r["claimed_text"], "--page", r["page"]],
                           "legacy-sha1", r.get("lint") or "off"))

    def add_c(rows, n, label):
        for r in evenly(rows, n):
            token = r.get("in_scope_token") or r.get("primary_token")
            if not token:
                continue
            sample.append((f"c:{label}:{r['doc_id']}", D2 / f"{r['doc_id']}.pdf", "auto",
                           ["--claim", "substring", "--text", token, "--page", "1"],
                           r["hash_policy"], "off"))

    add_c([r for r in c if r["hash_policy"] == "legacy-sha1" and r["in_scope_accepted"] == "1"], 4, "accept")
    add_c([r for r in c if r["hash_policy"] == "strict" and r["in_scope_value"] == "digest_alg_unsupported"], 2, "sha1")
    add_c([r for r in c if r["hash_policy"] == "legacy-sha1" and r["value"] == "annotation_appearance"], 2, "annotation")
    add_c([r for r in c if r["hash_policy"] == "legacy-sha1" and r["value"] == "claim_mismatch"], 2, "mismatch")
    for r in evenly([r for r in c if r["post_signature"] not in ("", "none") and r["hash_policy"] == "legacy-sha1" and r["in_scope_accepted"] == "1"], 6):
        token = r.get("in_scope_token")
        if token:
            sample.append((f"c:ltv:{r['doc_id']}", D2 / f"{r['doc_id']}.pdf", "auto",
                           ["--claim", "substring", "--text", token, "--page", "1"], "legacy-sha1", "off"))

    for r in evenly([r for r in ada if r["variant"] == "D3-ISA-1zz"], 6):
        item = r["item_id"]
        d1 = d1rows.get(r["base_config_id"], {})
        bits = int(re.search(r"rsa(\d+)", d1.get("key", "rsa2048-sha256")).group(1))
        sample.append((f"ada:{item}", D3 / item / "pdf3.pdf", certs[bits],
                       ["--claim", "substring", "--text", r["T_fake"], "--page", r["page"]],
                       "legacy-sha1", "off"))

    elf_sha = hashlib.sha256(ELF.read_bytes()).hexdigest()
    base["elf_sha256"] = elf_sha

    def one(case):
        label, pdf, h_pk, claim, policy, lint = case
        cmd = [str(SPDF_EXEC), "execute", "--pdf", str(pdf), "--h-pk", h_pk,
               "--hash-policy", policy, "--lint", lint, "--json", "--elf", str(ELF)] + claim
        rc, out, err = run(cmd, timeout=600)
        try:
            j = json.loads(out)
        except json.JSONDecodeError:
            j = {"equal": False, "error": (err or out)[:300]}
        return label, pdf, policy, rc, j

    out: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for label, pdf, policy, rc, j in pool.map(one, sample):
            rec = dict(base)
            rec.update(
                experiment="c3-gate-d",
                config=label,
                repetition=1,
                pdf=pdf.name,
                hash_policy=policy,
                metric="verdict_equality",
                value=1 if j.get("equal") else 0,
                unit="bool",
                equal=1 if j.get("equal") else 0,
                exit=rc,
                native_code=(j.get("native") or {}).get("code", j.get("error", "")),
                guest_code=(j.get("guest") or {}).get("code", j.get("error", "")),
                cycles=j.get("cycles", ""),
                sig_offset=j.get("sig_offset", ""),
            )
            out.append(rec)
    write_csv(RAW / "gate-d-native-guest.csv", out)
    eq = sum(r["equal"] for r in out)
    lines = ["# Gate (d): native vs SP1 guest verdict equality", "",
             f"Stratified sample of {len(out)} runs (D1 CTRL, D3 + adaptive, D2 incl. annotations, false rejects and LTV).",
             f"ELF `spdf/elf/spdf-guest` sha256 `{base.get('elf_sha256', '')}`; executor sp1-sdk (see PINS.md).",
             f"- identical verdicts: **{eq}/{len(out)}**", ""]
    if eq != len(out):
        lines += ["| config | native | guest |", "|---|---|---|"]
        for r in out:
            if not r["equal"]:
                lines.append(f"| {r['config']} | {r['native_code']} | {r['guest_code']} |")
    cyc = [int(r["cycles"]) for r in out if str(r["cycles"]).isdigit()]
    if cyc:
        cyc.sort()
        lines += ["", f"- cycles: min {cyc[0]}, median {cyc[len(cyc) // 2]}, max {cyc[-1]} (instruction count from the executor report; load-independent)"]
    DERIVED.mkdir(parents=True, exist_ok=True)
    (DERIVED / "c3-gate-d-native-guest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[2:]))
    return 0 if eq == len(out) else 1


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="SPDF acceptance gates")
    ap.add_argument("gate", choices=["a", "b", "c", "d"])
    ap.add_argument("--out", type=Path, default=None,
                    help="raw CSV directory (default results/raw/c3)")
    ap.add_argument("--derived", type=Path, default=None,
                    help="derived table directory (default results/derived)")
    args = ap.parse_args()
    global RAW, DERIVED
    if args.out is not None:
        RAW = args.out if args.out.is_absolute() else ROOT / args.out
    if args.derived is not None:
        DERIVED = args.derived if args.derived.is_absolute() else ROOT / args.derived
    workers = int(os.environ.get("SPDF_WORKERS", "8"))
    gate = args.gate
    if gate == "a":
        return gate_a(workers)
    if gate == "b":
        return gate_b(workers)
    if gate == "c":
        return gate_c(workers)
    if gate == "d":
        return gate_d(workers)
    print("usage: gates.py a|b|c|d", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
