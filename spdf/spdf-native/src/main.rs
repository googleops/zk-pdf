//! `spdf` — native verifier, text extractor and hint tool for the SPDF relation.
//!
//! Exit codes: 0 accept, 1 reject (typed code printed), 2 usage or I/O error.

use clap::{Args, Parser, Subcommand, ValueEnum};
use std::path::PathBuf;
use std::process::ExitCode;

use spdf_core::claims::{Claim, ClaimWitness, FieldOp};
use spdf_core::cms::{self, HashPolicy};
use spdf_core::content;
use spdf_core::doc;
use spdf_core::lint::LintPolicy;
use spdf_core::resolver::Reader;
use spdf_core::sig::SignatureInfo;
use spdf_core::verify::{self, PagePolicy, Policy, Statement, Witness};
#[cfg(feature = "sp1")]
use spdf_core::verify::GuestOutput;

mod hints;
mod pem;

#[derive(Parser)]
#[command(name = "spdf", about = "SPDF native verifier: sound claims over legacy-signed PDFs")]
struct Cli {
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Verify one claim (R1-R6, X1-X6, Text(S,p), claim, lint).
    Verify(VerifyArgs),
    /// Print Text(S, p) of the signed revision.
    Text(TextArgs),
    /// List signature-dictionary candidates and which pass R1-R6.
    Hints { pdf: PathBuf },
    /// Print SHA-256(SPKI) (h_pk) of a certificate file.
    Keyhash { cert: PathBuf },
    /// Run the SP1 guest on the request and compare its committed verdict with the native one.
    #[cfg(feature = "sp1")]
    Execute(Box<ExecuteArgs>),
    /// Prove the SP1 guest's verdict with a compressed proof on the local CPU prover and verify it.
    #[cfg(feature = "sp1")]
    Prove(Box<ProveArgs>),
}

#[cfg(feature = "sp1")]
#[derive(Args)]
struct ProveArgs {
    #[command(flatten)]
    verify: VerifyArgs,
    /// Guest ELF from `cargo prove build` (default: `spdf/elf/spdf-guest`).
    #[arg(long)]
    elf: Option<PathBuf>,
}

#[cfg(feature = "sp1")]
#[derive(Args)]
struct ExecuteArgs {
    #[command(flatten)]
    verify: VerifyArgs,
    /// Guest ELF from `cargo prove build` (default: `spdf/elf/spdf-guest`).
    #[arg(long)]
    elf: Option<PathBuf>,
}

#[derive(Debug, Clone, Copy, ValueEnum)]
enum ClaimKind {
    Substring,
    Commit,
    Field,
}

#[derive(Debug, Clone, Copy, ValueEnum)]
enum OpKind {
    Eq,
    Ge,
    Le,
    Range,
}

#[derive(Debug, Clone, Copy, ValueEnum)]
enum LintKind {
    Off,
    Strict,
    Relaxed,
}

#[derive(Debug, Clone, Copy, ValueEnum)]
enum HashKind {
    Strict,
    LegacySha1,
}

#[derive(Args)]
struct VerifyArgs {
    #[arg(long)]
    pdf: PathBuf,
    /// Offset of the signature dictionary, or `auto` (first candidate passing R1-R6).
    #[arg(long, default_value = "auto")]
    sig_offset: String,
    /// h_pk as 64 hex chars, or `auto` (the signer certificate of the chosen signature).
    #[arg(long, default_value = "auto")]
    h_pk: String,
    /// Signer certificate (PEM or DER); its SHA-256(SPKI) is h_pk.
    #[arg(long)]
    cert: Option<PathBuf>,

    #[arg(long, value_enum, default_value = "substring")]
    claim: ClaimKind,
    /// T for C-substring/C-commit.
    #[arg(long)]
    text: Option<String>,
    /// SHA-256(T) as hex for a hidden C-substring.
    #[arg(long)]
    h_text: Option<String>,
    /// SHA-256(T || salt) as hex for C-commit.
    #[arg(long)]
    h_commit: Option<String>,
    #[arg(long)]
    salt: Option<String>,

    /// C-field anchor.
    #[arg(long)]
    anchor: Option<String>,
    #[arg(long, value_enum)]
    op: Option<OpKind>,
    #[arg(long)]
    value: Option<String>,
    #[arg(long)]
    lo: Option<String>,
    #[arg(long)]
    hi: Option<String>,

    /// 1-based page number.
    #[arg(long, default_value_t = 1)]
    page: u32,
    /// Keep the page private (the witness supplies it).
    #[arg(long)]
    page_hidden: bool,
    #[arg(long, value_enum, default_value = "strict")]
    lint: LintKind,
    #[arg(long, value_enum, default_value = "strict")]
    hash_policy: HashKind,
    #[arg(long, default_value = "")]
    scope: String,
    #[arg(long)]
    json: bool,
}

#[derive(Args)]
struct TextArgs {
    #[arg(long)]
    pdf: PathBuf,
    #[arg(long, default_value = "auto")]
    sig_offset: String,
    #[arg(long, default_value_t = 1)]
    page: u32,
    /// Include the adjacent-string gap records (segmentation analysis).
    #[arg(long)]
    gaps: bool,
    /// Print the annotation appearance streams' text instead (out of §5 scope; diagnostics).
    #[arg(long)]
    annotations: bool,
    #[arg(long)]
    json: bool,
}

fn main() -> ExitCode {
    match run(Cli::parse()) {
        Ok(code) => ExitCode::from(code),
        Err(e) => {
            eprintln!("spdf: {e}");
            ExitCode::from(2)
        }
    }
}

fn run(cli: Cli) -> Result<u8, String> {
    match cli.cmd {
        Cmd::Verify(a) => cmd_verify(a),
        #[cfg(feature = "sp1")]
        Cmd::Execute(a) => cmd_execute(*a),
        #[cfg(feature = "sp1")]
        Cmd::Prove(a) => cmd_prove(*a),
        Cmd::Text(a) => cmd_text(a),
        Cmd::Hints { pdf } => cmd_hints(&pdf),
        Cmd::Keyhash { cert } => cmd_keyhash(&cert),
    }
}

fn parse_hex32(s: &str) -> Result<[u8; 32], String> {
    let bytes = hex::decode(s).map_err(|e| format!("h_pk is not hex: {e}"))?;
    bytes.try_into().map_err(|_| "h_pk must be 32 bytes (64 hex chars)".to_string())
}

fn hash_policy(k: HashKind) -> HashPolicy {
    match k {
        HashKind::Strict => HashPolicy::Strict,
        HashKind::LegacySha1 => HashPolicy::LegacySha1,
    }
}

fn lint_policy(k: LintKind) -> LintPolicy {
    match k {
        LintKind::Off => LintPolicy::Off,
        LintKind::Strict => LintPolicy::Strict,
        LintKind::Relaxed => LintPolicy::Relaxed,
    }
}

fn build_claim(a: &VerifyArgs) -> Result<(Claim, ClaimWitness), String> {
    let mut w = ClaimWitness::default();
    let claim = match a.claim {
        ClaimKind::Substring => {
            if let Some(t) = &a.text {
                Claim::Substring { text: t.as_bytes().to_vec() }
            } else if let Some(h) = &a.h_text {
                w.text = a.text.as_ref().map(|t| t.as_bytes().to_vec());
                Claim::SubstringHidden { h_text: parse_hex32(h)? }
            } else {
                return Err("substring claims need --text (public) or --h-text".into());
            }
        }
        ClaimKind::Commit => {
            let h = a.h_commit.as_deref().ok_or("commit claims need --h-commit")?;
            w.text = Some(a.text.as_deref().ok_or("commit claims need --text (the witness text)")?.as_bytes().to_vec());
            w.salt = Some(a.salt.as_deref().ok_or("commit claims need --salt")?.as_bytes().to_vec());
            Claim::Commit { h_commit: parse_hex32(h)? }
        }
        ClaimKind::Field => {
            let anchor = a.anchor.as_deref().ok_or("field claims need --anchor")?.as_bytes().to_vec();
            let op = match a.op.ok_or("field claims need --op")? {
                OpKind::Eq => FieldOp::Eq(a.value.clone().ok_or("--op eq needs --value")?),
                OpKind::Ge => FieldOp::Ge(a.value.clone().ok_or("--op ge needs --value")?),
                OpKind::Le => FieldOp::Le(a.value.clone().ok_or("--op le needs --value")?),
                OpKind::Range => FieldOp::InRange(a.lo.clone().ok_or("--op range needs --lo")?, a.hi.clone().ok_or("--op range needs --hi")?),
            };
            Claim::Field { anchor, op }
        }
    };
    Ok((claim, w))
}

fn build_request(a: &VerifyArgs) -> Result<(Statement, Witness, u64), String> {
    let file = std::fs::read(&a.pdf).map_err(|e| format!("{}: {e}", a.pdf.display()))?;
    let (claim, claim_witness) = build_claim(a)?;
    // Structural discovery is hash-policy independent (a SHA-1 signature is still an issuer
    // signature); the requested policy applies in the relation itself.
    let (auto_offset, structural) = hints::choose(&file, HashPolicy::LegacySha1);
    let sig_offset = if a.sig_offset == "auto" {
        auto_offset.ok_or("no signature-dictionary candidate in the file")? as u64
    } else {
        a.sig_offset.parse().map_err(|_| "--sig-offset must be a byte offset or `auto`")?
    };
    let h_pk = if let Some(cert) = &a.cert {
        let der = pem::certificate_der(&std::fs::read(cert).map_err(|e| format!("{}: {e}", cert.display()))?).map_err(|e| e.to_string())?;
        spdf_core::hash::sha256(&cms::certificate_spki(&der).map_err(|e| e.to_string())?)
    } else if a.h_pk == "auto" {
        match &structural {
            Some(s) if s.offset as u64 == sig_offset => hints::h_pk_of(s),
            Some(s) => hints::h_pk_of(s),
            // No structurally valid signature: the relation rejects before R5 needs h_pk.
            None => [0u8; 32],
        }
    } else {
        parse_hex32(&a.h_pk)?
    };
    let policy = Policy {
        hash: hash_policy(a.hash_policy),
        lint: lint_policy(a.lint),
        page: if a.page_hidden { PagePolicy::Hidden } else { PagePolicy::Public(a.page) },
    };
    let st = Statement { h_pk, claim, policy, scope: a.scope.as_bytes().to_vec() };
    let w = Witness { file, sig_offset, page: a.page, claim: claim_witness };
    Ok((st, w, sig_offset))
}

fn cmd_verify(a: VerifyArgs) -> Result<u8, String> {
    let (st, w, sig_offset) = build_request(&a)?;
    match verify::verify_detailed(&st, &w) {
        Ok(o) => {
            if a.json {
                let v = serde_json::json!({
                    "result": "accept",
                    "code": "accept",
                    "result_id": o.accept.result,
                    "h_pk": hex::encode(o.accept.h_pk),
                    "sig_offset": sig_offset,
                    "page": o.accept.page,
                    "lint_report": o.accept.lint_report,
                    "nullifier": hex::encode(o.accept.nullifier),
                    "xref_sections": o.xref_sections,
                    "text_len": o.text.len(),
                });
                println!("{v}");
            } else {
                println!("accept: page {} lint 0x{:03x} nullifier {}", o.accept.page, o.accept.lint_report, hex::encode(o.accept.nullifier));
            }
            Ok(0)
        }
        Err(e) => {
            if a.json {
                let v = serde_json::json!({
                    "result": "reject",
                    "code": e.code.name(),
                    "result_id": e.code.id(),
                    "detail": e.detail,
                    "sig_offset": sig_offset,
                    "rule": e.code.rule(),
                });
                println!("{v}");
            } else {
                eprintln!("reject: {} ({}) [{:?}]", e.code.name(), e.detail, e.code.rule());
            }
            Ok(1)
        }
    }
}

#[cfg(feature = "sp1")]
fn cmd_execute(a: ExecuteArgs) -> Result<u8, String> {
    use sp1_sdk::{ProverClient, SP1Stdin};
    let (st, w, sig_offset) = build_request(&a.verify)?;
    let native = verify::verify_detailed(&st, &w);
    let native_json = match &native {
        Ok(o) => serde_json::json!({
            "result": "accept",
            "code": "accept",
            "result_id": o.accept.result,
            "nullifier": hex::encode(o.accept.nullifier),
            "h_pk": hex::encode(o.accept.h_pk),
            "page": o.accept.page,
            "lint_report": o.accept.lint_report,
        }),
        Err(e) => serde_json::json!({
            "result": "reject",
            "code": e.code.name(),
            "result_id": e.code.id(),
            "detail": e.detail,
        }),
    };
    let elf = a.elf.unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../elf/spdf-guest"));
    let elf_bytes = std::fs::read(&elf).map_err(|e| {
        format!(
            "{}: {e} (build with `cd spdf/spdf-guest && cargo prove build --elf-name spdf-guest --output-directory ../elf`)",
            elf.display()
        )
    })?;
    let client = ProverClient::from_env();
    let mut stdin = SP1Stdin::new();
    stdin.write(&st);
    stdin.write(&w);
    let (mut public_values, report) =
        client.execute(&elf_bytes, &stdin).run().map_err(|e| format!("guest execution failed: {e}"))?;
    let out: GuestOutput = public_values.read();
    let guest_json = match &out {
        GuestOutput::Accept(u) => serde_json::json!({
            "result": "accept",
            "code": "accept",
            "result_id": u.result,
            "nullifier": hex::encode(u.nullifier),
            "h_pk": hex::encode(u.h_pk),
            "page": u.page,
            "lint_report": u.lint_report,
        }),
        GuestOutput::Reject { code } => serde_json::json!({
            "result": "reject",
            "code": spdf_core::error::Code::from_id(*code).map(|c| c.name()).unwrap_or("unknown"),
            "result_id": *code,
        }),
    };
    let equal = match (&native, &out) {
        (Ok(o), GuestOutput::Accept(u)) => {
            o.accept.result == u.result
                && o.accept.nullifier == u.nullifier
                && o.accept.h_pk == u.h_pk
                && o.accept.page == u.page
                && o.accept.lint_report == u.lint_report
        }
        (Err(e), GuestOutput::Reject { code }) => e.code.id() == *code,
        _ => false,
    };
    println!(
        "{}",
        serde_json::json!({
            "native": native_json,
            "guest": guest_json,
            "equal": equal,
            "sig_offset": sig_offset,
            "cycles": report.total_instruction_count(),
            // H3': expose the guest's `cycle-tracker-report` markers (profile ELF) to the harness.
            // Empty for the plain ELF; additive, so the committed verdict/cycle output is unchanged.
            "regions": report.cycle_tracker,
            "region_invocations": report.invocation_tracker,
        })
    );
    Ok(if equal { 0 } else { 1 })
}

#[cfg(feature = "sp1")]
fn cmd_prove(a: ProveArgs) -> Result<u8, String> {
    use sp1_sdk::{Prover, ProverClient, SP1Stdin};
    use std::time::Instant;
    let (st, w, _sig_offset) = build_request(&a.verify)?;
    let elf = a.elf.unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../elf/spdf-guest"));
    let elf_bytes = std::fs::read(&elf).map_err(|e| {
        format!(
            "{}: {e} (build with `cd spdf/spdf-guest && cargo prove build --elf-name spdf-guest --output-directory ../elf`)",
            elf.display()
        )
    })?;
    let client = ProverClient::builder().cpu().build();
    let mut stdin = SP1Stdin::new();
    stdin.write(&st);
    stdin.write(&w);
    let (_pv, report) =
        client.execute(&elf_bytes, &stdin).run().map_err(|e| format!("guest execution failed: {e}"))?;
    let (pk, vk) = client.setup(&elf_bytes);
    let t0 = Instant::now();
    let proof = client
        .prove(&pk, &stdin)
        .compressed()
        .run()
        .map_err(|e| format!("proof generation failed: {e}"))?;
    let prove_s = t0.elapsed().as_secs_f64();
    let proof_bytes = bincode::serialize(&proof).map_err(|e| format!("proof serialization failed: {e}"))?.len();
    let t1 = Instant::now();
    client.verify(&proof, &vk).map_err(|e| format!("proof verification failed: {e}"))?;
    let verify_s = t1.elapsed().as_secs_f64();
    println!(
        "{}",
        serde_json::json!({
            "cycles": report.total_instruction_count(),
            "prove_s": prove_s,
            "verify_s": verify_s,
            "proof_bytes": proof_bytes,
        })
    );
    Ok(0)
}

fn cmd_text(a: TextArgs) -> Result<u8, String> {
    let file = std::fs::read(&a.pdf).map_err(|e| format!("{}: {e}", a.pdf.display()))?;
    let (auto_offset, _) = hints::choose(&file, HashPolicy::LegacySha1);
    let sig_offset = if a.sig_offset == "auto" {
        auto_offset.ok_or("no signature-dictionary candidate in the file")? as u64
    } else {
        a.sig_offset.parse().map_err(|_| "--sig-offset must be a byte offset or `auto`")?
    };
    let sig = SignatureInfo::derive(&file, sig_offset as usize).map_err(|e| e.to_string())?;
    let xref = sig.build_xref(&file).map_err(|e| e.to_string())?;
    let mut reader = Reader::new(sig.signed_revision(&file), sig.contents, xref);
    if a.page == 0 {
        return Err("page numbers are 1-based".into());
    }
    let page = doc::load_page(&mut reader, a.page - 1).map_err(|e| e.to_string())?;
    if a.annotations {
        let text = content::extract_annotation_text(&mut reader, &page).map_err(|e| e.to_string())?;
        if a.json {
            println!("{}", serde_json::json!({ "page": a.page, "annotation_text": text }));
        } else {
            print!("{text}");
        }
        return Ok(0);
    }
    let content = if a.gaps {
        content::extract_page_text_with_gaps(&mut reader, &page).map_err(|e| e.to_string())?
    } else {
        content::extract_page_text(&mut reader, &page).map_err(|e| e.to_string())?
    };
    if a.json {
        let gaps: Vec<serde_json::Value> = content
            .gaps
            .iter()
            .filter(|g| g.along_em.is_finite() && g.perp_em.is_finite())
            .map(|g| {
                serde_json::json!({
                    "along_em": g.along_em,
                    "perp_em": g.perp_em,
                    "prev_x": g.prev_x,
                    "prev_y": g.prev_y,
                    "next_x": g.next_x,
                    "next_y": g.next_y,
                    "kind": match g.kind {
                        content::GapKind::None => "none",
                        content::GapKind::Space => "space",
                        content::GapKind::Line => "line",
                    },
                })
            })
            .collect();
        let v = serde_json::json!({
            "page": a.page,
            "text": content.text,
            "events": content.events.len(),
            "paints": content.paints.len(),
            "gaps": gaps,
        });
        println!("{v}");
    } else {
        print!("{}", content.text);
    }
    Ok(0)
}

fn cmd_hints(pdf: &PathBuf) -> Result<u8, String> {
    let file = std::fs::read(pdf).map_err(|e| format!("{}: {e}", pdf.display()))?;
    let all = hints::candidates(&file);
    let valid = hints::structurally_valid(&file, HashPolicy::LegacySha1);
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let _ = now;
    let v = serde_json::json!({
        "candidates": all,
        "structurally_valid": valid.iter().map(|s| s.offset).collect::<Vec<_>>(),
        "chosen": hints::choose(&file, HashPolicy::LegacySha1).0,
        "h_pk": valid.first().map(|s| hex::encode(hints::h_pk_of(s))),
    });
    println!("{v}");
    Ok(0)
}

fn cmd_keyhash(cert: &PathBuf) -> Result<u8, String> {
    let der = pem::certificate_der(&std::fs::read(cert).map_err(|e| format!("{}: {e}", cert.display()))?).map_err(|e| e.to_string())?;
    let spki = cms::certificate_spki(&der).map_err(|e| e.to_string())?;
    println!("{}", hex::encode(spdf_core::hash::sha256(&spki)));
    Ok(0)
}
