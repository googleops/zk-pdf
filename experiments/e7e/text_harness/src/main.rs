//! Dump zkPDF's extracted page text plus signature status for D2 claim selection.
//! Text is hex-encoded so arbitrary Unicode/newlines survive the line protocol.
use std::env;
use std::fs;

fn main() {
    let path = match env::args().nth(1) {
        Some(p) => p,
        None => {
            eprintln!("usage: e7e-text-harness <file.pdf>");
            std::process::exit(2);
        }
    };
    let bytes = match fs::read(&path) {
        Ok(b) => b,
        Err(e) => {
            println!("file={path}");
            println!("read_error={e}");
            std::process::exit(1);
        }
    };
    println!("file={path}");
    println!("file_bytes={}", bytes.len());
    match zkpdf_core::verify_pdf_signature(&bytes) {
        Ok(result) => println!("signature_valid={}", result.is_valid),
        Err(e) => {
            println!("signature_valid=false");
            println!("signature_error={e}");
        }
    }
    match zkpdf_core::extract_text(bytes) {
        Ok(pages) => {
            println!("extract=OK pages={}", pages.len());
            if let Some(text) = pages.first() {
                println!("page[0].bytes={}", text.as_bytes().len());
                println!("page[0].hex={}", hex(text.as_bytes()));
            }
        }
        Err(e) => println!("extract=ERR {e}"),
    }
}

fn hex(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}
