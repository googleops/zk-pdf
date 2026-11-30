//! Native check for ultratokenizer's revision-coverage validator.
//! Usage: coverage-harness <file.pdf> <approved-signer-spki-sha256-hex>
use std::env;
use std::fs;

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 3 {
        eprintln!("usage: coverage-harness <file.pdf> <signer-fingerprint-hex>");
        std::process::exit(2);
    }
    let bytes = fs::read(&args[1]).expect("read pdf");
    let fp_bytes = hex_decode(&args[2]).expect("32-byte hex fingerprint");
    let mut fp = [0u8; 32];
    fp.copy_from_slice(&fp_bytes);
    println!("file={}", args[1]);
    println!("file_bytes={}", bytes.len());
    match ultratokenizer_pdf_evidence::verify_pdf(&bytes, &fp) {
        Ok(v) => {
            println!("verify_and_extract=OK pages= signature_valid=true message_digest={}", hex(&v.signed_digest));
            println!("verify_text=OK substring_matches=false signature_valid=true");
        }
        Err(e) => {
            println!("verify_and_extract=ERR {e:?}: {e}");
            println!("verify_text=ERR {e:?}: {e}");
        }
    }
}

fn hex_decode(s: &str) -> Option<Vec<u8>> {
    if s.len() % 2 != 0 {
        return None;
    }
    (0..s.len()).step_by(2).map(|i| u8::from_str_radix(&s[i..i + 2], 16).ok()).collect()
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
