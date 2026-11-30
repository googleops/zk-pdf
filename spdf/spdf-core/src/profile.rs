//! SP1 cycle-tracker markers for the `profile` feature (H3' R-exec-prof).
//!
//! With `--features profile` on a zkVM target the guest writes one
//! `cycle-tracker-report-start: <name>` / `cycle-tracker-report-end: <name>` syscall to fd 1 per
//! region; sp1-core-executor accumulates the cycles between them in `ExecutionReport::cycle_tracker`.
//! Everywhere else (host builds, default features) the macros expand to the wrapped expression
//! with no side effect, so the relation and its verdicts are unchanged.

#[cfg(all(feature = "profile", target_os = "zkvm"))]
pub(crate) fn ct_marker(line: alloc::string::String) {
    sp1_zkvm::io::write(1, line.as_bytes());
}

#[cfg(all(feature = "profile", target_os = "zkvm"))]
macro_rules! ct_start {
    ($name:expr) => {
        crate::profile::ct_marker(::alloc::format!("cycle-tracker-report-start: {}\n", $name))
    };
}

#[cfg(all(feature = "profile", target_os = "zkvm"))]
macro_rules! ct_end {
    ($name:expr) => {
        crate::profile::ct_marker(::alloc::format!("cycle-tracker-report-end: {}\n", $name))
    };
}

#[cfg(not(all(feature = "profile", target_os = "zkvm")))]
macro_rules! ct_start {
    ($name:expr) => {{
        let _ = $name;
    }};
}

#[cfg(not(all(feature = "profile", target_os = "zkvm")))]
macro_rules! ct_end {
    ($name:expr) => {{
        let _ = $name;
    }};
}

/// Region around an expression: `ct_report!("name", call(args))`.
#[cfg(all(feature = "profile", target_os = "zkvm"))]
macro_rules! ct_report {
    ($name:expr, $body:expr) => {{
        crate::profile::ct_marker(::alloc::format!("cycle-tracker-report-start: {}\n", $name));
        let __ct_result = $body;
        crate::profile::ct_marker(::alloc::format!("cycle-tracker-report-end: {}\n", $name));
        __ct_result
    }};
}

#[cfg(not(all(feature = "profile", target_os = "zkvm")))]
macro_rules! ct_report {
    ($name:expr, $body:expr) => {{
        let _ = $name;
        $body
    }};
}
