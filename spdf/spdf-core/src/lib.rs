//! `spdf-core`: strict reader for legacy-signed PDFs (spec `docs/07-spdf-spec.md`).
//!
//! Relation `R_SPDF(x; F, η)` (spec §2–§6): derive the signed revision `S` from the issuer's
//! signature (R1–R6), resolve every object through `S`'s xref chain (X1–X6), evaluate the claim
//! over `Text(S, p)` (§5), and apply the optional visibility lint (§6).
//!
//! `no_std + alloc` so that the identical code runs natively (hint builder, verifier CLI) and in
//! the SP1 guest. Bytes after `S` are never read.
#![no_std]
#![forbid(unsafe_code)]
extern crate alloc;

#[macro_use]
mod profile;
#[cfg(test)]
extern crate std;

pub mod agl;
pub mod claims;
pub mod cmap;
pub mod cms;
pub mod content;
pub mod doc;
pub mod encoding;
pub mod error;
pub mod hash;
pub mod filters;
pub mod fonts;
pub mod lexer;
pub mod lint;
pub mod object;
pub mod resolver;
pub mod sig;
pub mod std14;
pub mod verify;
pub mod xref;

pub use error::{Code, Error, Result};
