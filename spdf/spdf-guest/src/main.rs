//! SPDF SP1 v5 guest: the same `spdf-core` relation, committing the public values.
//!
//! Reads `(Statement, Witness)` from stdin (bincode, via `sp1_zkvm::io::read`), runs
//! `verify::verify` and commits one [`GuestOutput`]: the acceptance public values, or the typed
//! reject code. The guest never scans `S` linearly (verify-not-search).

#![no_main]
sp1_zkvm::entrypoint!(main);

use spdf_core::verify::{self, GuestOutput, Statement, Witness};

pub fn main() {
    let statement: Statement = sp1_zkvm::io::read();
    let witness: Witness = sp1_zkvm::io::read();
    let out = match verify::verify(&statement, &witness) {
        Ok(accept) => GuestOutput::Accept(accept),
        Err(e) => GuestOutput::Reject { code: e.code.id() },
    };
    sp1_zkvm::io::commit(&out);
}
