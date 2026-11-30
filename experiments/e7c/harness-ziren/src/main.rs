//! Native adapter for zkpdf-ziren's guest API: `verify_text(pdf, page, substring)`.
//! Output format matches the E7a harness so the same runner can parse it.
use std::env;
use std::fs;

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 4 {
        eprintln!("usage: ziren-harness <file.pdf> --text <s> [--page N]");
        std::process::exit(2);
    }
    let path = &args[1];
    let mut needle = String::new();
    let mut page: usize = 0;
    let mut i = 2;
    while i < args.len() {
        match args[i].as_str() {
            "--text" => {
                i += 1;
                needle = args.get(i).cloned().unwrap_or_default();
            }
            "--page" => {
                i += 1;
                page = args.get(i).and_then(|s| s.parse().ok()).unwrap_or(0);
            }
            _ => {}
        }
        i += 1;
    }
    let bytes = fs::read(path).expect("read pdf");
    println!("file={path}");
    println!("file_bytes={}", bytes.len());

    let sig = signature_validator::verify_pdf_signature(&bytes).unwrap_or(false);
    let pages = extractor::extract_text(bytes.clone()).unwrap_or_default();
    println!(
        "verify_and_extract=OK pages={} signature_valid={} message_digest=",
        pages.len(),
        sig
    );
    for (idx, text) in pages.iter().enumerate() {
        println!("page[{idx}].chars={}", text.chars().count());
    }
    match pages.get(page).map(|t| t.find(&needle)).flatten() {
        Some(off) => println!("match_offset={off}"),
        None => println!("match_offset=NOT_FOUND"),
    }
    // Mirror circuits/guest/src/main.rs: `verify_text(...).is_ok()`, i.e. a
    // valid signature commits true even when the page text does not contain
    // the claim. Print both the guest value and the underlying boolean.
    match zkpdf_core::verify_text(bytes.clone(), page as u8, &needle) {
        Ok(m) => {
            println!("verify_text=OK substring_matches={} signature_valid={sig}", true);
            println!("text_contains={m}");
        }
        Err(e) => println!("verify_text=ERR {e}"),
    }
}
