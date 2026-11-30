//! Native drivers around zkPDF's own `pdf-utils` crates (the same code the guest runs, compiled
//! for the host):
//!   extract <pdf>            per-page text as JSON (what zkPDF's text extraction sees)
//!   verify  <pdf>            result of zkPDF's `verify_pdf_signature` (error text on reject)
//!   claim   <pdf> <page> <substr>  offset of `substr` in the extracted text of `page`, or -1
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let pdf = std::fs::read(&args[2]).unwrap_or_else(|e| panic!("read {}: {e}", args[2]));
    match args[1].as_str() {
        "extract" => {
            let pages = extractor::extract_text(pdf).unwrap_or_else(|e| panic!("{e:?}"));
            println!(
                "{}",
                serde_json::to_string(&pages.iter().map(|p| p.to_string()).collect::<Vec<String>>()).unwrap()
            );
        }
        "verify" => match signature_validator::verify_pdf_signature(&pdf) {
            Ok(res) => println!(
                "is_valid={} pubkey_bytes={} md_hex={}",
                res.is_valid,
                res.public_key.len(),
                res.message_digest.iter().map(|b| format!("{b:02x}")).collect::<String>()
            ),
            Err(e) => println!("ERROR: {e:?}"),
        },
        "claim" => {
            let page: usize = args[3].parse().unwrap();
            let pages = extractor::extract_text(pdf).unwrap_or_else(|e| panic!("{e:?}"));
            match pages.get(page).map(|t| t.find(&args[4])) {
                Some(Some(off)) => println!("{off}"),
                Some(None) => println!("-1"),
                None => println!("nopage"),
            }
        }
        other => panic!("unknown command {other}"),
    }
}
