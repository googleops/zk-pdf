"""Command-line interface for the D1 generator.

Examples
--------
    PYTHONPATH=data/generators python -m d1 pki
    PYTHONPATH=data/generators python -m d1 generate --all --workers 16
    PYTHONPATH=data/generators python -m d1 generate --sample 300 --strata all
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from . import pipeline, signing
from .config import (
    DEFAULT_GROUNDTRUTH,
    DEFAULT_MANIFEST,
    DEFAULT_OUT,
    DEFAULT_PKI,
    FACTOR_ORDER,
    Config,
    all_configs,
    stratified_sample,
)


def _parse_strata(value: str) -> tuple[str, ...]:
    if value in ("", "all", None):
        return FACTOR_ORDER
    names = tuple(part.strip() for part in value.split(",") if part.strip())
    unknown = set(names) - set(FACTOR_ORDER)
    if unknown:
        raise SystemExit(f"unknown strata factors: {sorted(unknown)}")
    return names


def _normalise_manifest(path: Path) -> None:
    if not path.exists():
        return
    rows = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            rows[row["config_id"]] = row
    ordered = [rows[key] for key in sorted(rows)]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=pipeline.MANIFEST_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(ordered)


def _normalise_groundtruth(path: Path) -> None:
    if not path.exists():
        return
    records = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            records[record["config_id"]] = record
    with open(path, "w", encoding="utf-8") as f:
        for key in sorted(records):
            f.write(json.dumps(records[key], sort_keys=True, ensure_ascii=False) + "\n")


def cmd_pki(args: argparse.Namespace) -> int:
    out = Path(args.out)
    root, issuers = signing.ensure_pki(out, force=args.force)
    print(f"root: {root}")
    for issuer in issuers:
        print(f"issuer RSA-{issuer.key_size}: {issuer.cert_path}")
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    started = datetime.now(timezone.utc)
    out_dir = Path(args.out)
    manifest = Path(args.manifest)
    groundtruth = Path(args.groundtruth)
    pki_dir = Path(args.pki)
    signing.ensure_pki(pki_dir)
    from .assets import ensure_assets

    ensure_assets()

    if args.all:
        configs = all_configs()
    elif args.sample:
        strata = _parse_strata(args.strata)
        configs = stratified_sample(all_configs(), args.sample, seed=args.sample_seed, strata=strata)
    else:
        raise SystemExit("choose --all or --sample N")
    if args.limit:
        configs = configs[: args.limit]

    if args.resume:
        done = pipeline.read_done(manifest)
        before = len(configs)
        configs = [c for c in configs if c.config_id not in done]
        print(f"resume: {before - len(configs)} already done, {len(configs)} remaining")

    print(f"generating {len(configs)} configs with {args.workers} workers")
    print(f"  output:      {out_dir}")
    print(f"  manifest:    {manifest}")
    print(f"  groundtruth: {groundtruth}")

    rows: list[dict] = []
    errors: list[dict] = []
    errors_path = out_dir / "_errors.jsonl"
    out_dir.mkdir(parents=True, exist_ok=True)
    started_at = time.monotonic()

    def on_result(cfg: Config, row: dict) -> None:
        rows.append(row)
        pipeline.append_manifest_row(manifest, row)
        pipeline.append_groundtruth(groundtruth, pipeline.groundtruth_for(cfg))
        status = "cached" if row.get("_cached") else "new"
        print(
            f"[{len(rows):5d}/{len(configs):5d}] {cfg.config_id:55s} "
            f"{row['file_bytes']:>9d} B  {status}",
            flush=True,
        )

    if args.workers <= 1:
        for index, cfg in enumerate(configs, 1):
            try:
                row = pipeline.process_config(cfg, out_dir, pki_dir, args.keep_workdir)
                on_result(cfg, row)
            except Exception as exc:
                err = {
                    "config_id": cfg.config_id,
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc(),
                }
                errors.append(err)
                with open(errors_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(err) + "\n")
                print(f"[{index:5d}/{len(configs):5d}] {cfg.config_id:55s} ERROR {exc}", flush=True)
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = {
                pool.submit(
                    pipeline.process_config, cfg, out_dir, pki_dir, args.keep_workdir
                ): cfg
                for cfg in configs
            }
            for future in as_completed(futures):
                cfg = futures[future]
                try:
                    row = future.result()
                    on_result(cfg, row)
                except Exception as exc:
                    err = {
                        "config_id": cfg.config_id,
                        "error": f"{type(exc).__name__}: {exc}",
                        "traceback": traceback.format_exc(),
                    }
                    errors.append(err)
                    with open(errors_path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(err) + "\n")
                    print(f"{cfg.config_id:55s} ERROR {exc}", flush=True)

    _normalise_manifest(manifest)
    _normalise_groundtruth(groundtruth)

    meta = pipeline.run_metadata(args.command_line, started, rows, errors)
    meta["elapsed_wall_seconds"] = round(time.monotonic() - started_at, 3)
    meta["errors_file"] = str(errors_path) if errors else None
    raw_dir = Path(__file__).resolve().parents[3] / "results" / "raw" / "d1-generation"
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    (raw_dir / f"run-{stamp}.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    (raw_dir / "run-latest.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(meta, indent=2))
    if errors:
        print(f"{len(errors)} configs failed; see {errors_path}", file=sys.stderr)
        return 1
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    from . import summarise

    rows = summarise.read_rows(Path(args.manifest))
    summarise.check_config_ids(rows)
    result = summarise.summarise(Path(args.manifest), Path(args.out))
    print(json.dumps(result, indent=2))
    return 0 if result["complete"] and not result["invalid_signatures"] else 1


def cmd_groundtruth(args: argparse.Namespace) -> int:
    from . import summarise
    from .config import config_from_id
    from .content import build_content, groundtruth_record

    rows = summarise.read_rows(Path(args.manifest))
    records = {}
    for row in rows:
        cfg = config_from_id(row["config_id"])
        records[cfg.config_id] = groundtruth_record(cfg, build_content(cfg))
    path = Path(args.groundtruth)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for key in sorted(records):
            f.write(
                json.dumps(records[key], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                + "\n"
            )
    tmp.replace(path)
    print(f"wrote {len(records)} records to {path}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    from . import summarise, verify

    if args.root:
        root = Path(args.root)
        pdf_dir, pki_dir = root / "d1", root / "pki"
    else:
        pdf_dir, pki_dir = Path(args.pdf_dir), Path(args.pki)
    rows = summarise.read_rows(Path(args.manifest))
    result = verify.verify_manifest(rows, pdf_dir, pki_dir, args.workers)
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "errors"}, indent=2))
    if result["errors"]:
        preview = dict(list(result["errors"].items())[:20])
        print(json.dumps({"error_preview": preview}, indent=2))
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="d1", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    pki = sub.add_parser("pki", help="create the test root CA and issuer certificates")
    pki.add_argument("--out", default=str(DEFAULT_PKI))
    pki.add_argument("--force", action="store_true")
    pki.set_defaults(func=cmd_pki)

    gen = sub.add_parser("generate", help="generate signed transcripts")
    mode = gen.add_mutually_exclusive_group(required=True)
    mode.add_argument("--all", action="store_true", help="full 3,240-config grid")
    mode.add_argument("--sample", type=int, metavar="N", help="stratified sample of N configs")
    gen.add_argument(
        "--strata",
        default="all",
        help="comma-separated factor names to balance, or 'all' (default)",
    )
    gen.add_argument("--sample-seed", type=int, default=0)
    gen.add_argument("--workers", type=int, default=1)
    gen.add_argument("--out", default=str(DEFAULT_OUT))
    gen.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    gen.add_argument("--groundtruth", default=str(DEFAULT_GROUNDTRUTH))
    gen.add_argument("--pki", default=str(DEFAULT_PKI))
    gen.add_argument("--resume", action="store_true")
    gen.add_argument("--limit", type=int, default=0)
    gen.add_argument("--keep-workdir", action="store_true")
    gen.set_defaults(func=cmd_generate)

    summary = sub.add_parser("summary", help="check and summarise a generated manifest")
    summary.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    summary.add_argument("--out", default=str(Path(__file__).resolve().parents[3] / "results" / "derived"))
    summary.set_defaults(func=cmd_summary)

    verify_cmd = sub.add_parser("verify", help="re-validate every PDF against its manifest row")
    verify_cmd.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    verify_cmd.add_argument(
        "--root",
        default=None,
        help="canonical data root; implies --pdf-dir ROOT/d1 and --pki ROOT/pki",
    )
    verify_cmd.add_argument("--pdf-dir", default=str(DEFAULT_OUT))
    verify_cmd.add_argument("--pki", default=str(DEFAULT_PKI))
    verify_cmd.add_argument("--workers", type=int, default=16)
    verify_cmd.add_argument(
        "--json",
        default=str(Path(__file__).resolve().parents[3] / "results" / "derived" / "d1-verify.json"),
    )
    verify_cmd.set_defaults(func=cmd_verify)

    gt = sub.add_parser("groundtruth", help="rebuild ground-truth JSONL from a manifest")
    gt.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    gt.add_argument("--groundtruth", default=str(DEFAULT_GROUNDTRUTH))
    gt.set_defaults(func=cmd_groundtruth)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(argv)
    args.command_line = "python -m d1 " + " ".join(argv)
    return args.func(args)
