//! Which boundary a run actually used, written for a caller that asked.
//!
//! `--attest <file>` before `--` names a file the runner writes once it has
//! chosen the boundary for this run, before the command starts:
//! `{"boundary": "<name>"}`. The native sandbox proof reads it from outside
//! the sandbox, so a run that fell through to another boundary, or never
//! reached one, cannot pass as the boundary that was expected. Without the
//! flag nothing is written.

use std::path::PathBuf;
use std::sync::OnceLock;

static TARGET: OnceLock<PathBuf> = OnceLock::new();

pub fn set(path: PathBuf) {
    let _ = TARGET.set(path);
}

pub fn record(boundary: &str) {
    if let Some(path) = TARGET.get() {
        let line = serde_json::json!({ "boundary": boundary }).to_string();
        let _ = std::fs::write(path, line);
    }
}
