//! The confined program the native sandbox proof runs (tests only).
//!
//! It is never installed: `scripts/build_native_runner.py` copies only the
//! runner and the MXC selftest. Each action does one observable thing so the
//! proof can check its effect from outside the sandbox:
//!
//! * `write <path> <text>` — write a file; exit 0 only if it was written.
//! * `attempt <ledger> <path> <text>` — first record in `<ledger>` (inside the
//!   workspace) that the program ran and is about to try, then try to write
//!   `<path>`. Exit 0 if that write landed, 11 if it was refused. The ledger is
//!   what tells a denied write apart from a program that never started.
//! * `connect <host:port>` — open a TCP connection, send one byte and wait for
//!   the listener's one-byte reply; exit 0 only after that round trip, 10
//!   otherwise. The round trip means a relay (the Linux proxy bridge) has
//!   reached the host before the program exits.
//! * `spin <path>` — append to a file forever.
//! * `spin-tree <path>` — start a descendant spinning on `<path>.child`, then
//!   spin on `<path>` itself, so cancellation must reach both.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::time::Duration;

fn spin(path: &str) -> ! {
    loop {
        if let Ok(mut file) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(path)
        {
            let _ = file.write_all(b".");
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

fn main() {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let action = arguments.first().map(String::as_str);
    match (action, arguments.get(1), arguments.get(2)) {
        (Some("write"), Some(path), Some(text)) => {
            let written = std::fs::write(path, text).is_ok();
            std::process::exit(if written { 0 } else { 1 });
        }
        (Some("attempt"), Some(ledger), Some(path)) => {
            if std::fs::write(ledger, format!("attempting {path}")).is_err() {
                std::process::exit(1);
            }
            let text = arguments.get(3).map(String::as_str).unwrap_or("changed");
            let written = std::fs::write(path, text).is_ok();
            std::process::exit(if written { 0 } else { 11 });
        }
        (Some("connect"), Some(address), _) => {
            let connected = address
                .parse::<SocketAddr>()
                .ok()
                .and_then(|target| TcpStream::connect_timeout(&target, Duration::from_secs(3)).ok())
                .is_some_and(|mut stream| {
                    let mut reply = [0u8; 1];
                    stream
                        .set_read_timeout(Some(Duration::from_secs(5)))
                        .is_ok()
                        && stream.write_all(b"x").is_ok()
                        && stream.read_exact(&mut reply).is_ok()
                });
            std::process::exit(if connected { 0 } else { 10 });
        }
        (Some("spin"), Some(path), _) => spin(path),
        (Some("spin-tree"), Some(path), _) => {
            let me = std::env::current_exe().unwrap_or_default();
            let started = std::process::Command::new(me)
                .args(["spin", &format!("{path}.child")])
                .spawn()
                .is_ok();
            if !started {
                std::process::exit(1);
            }
            spin(path)
        }
        _ => std::process::exit(2),
    }
}
