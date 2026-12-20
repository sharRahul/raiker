//! Native sandbox proof: the boundary Raiker ships, measured from the host.
//!
//! Runs only when `RAIKER_SANDBOX_PROOF` names the boundary this machine must
//! use (`bubblewrap`, `appcontainer` or `macos_account`) and
//! `RAIKER_SANDBOX_PROOF_REPORT` names a folder for the results. Anywhere else
//! every case returns at once, which is why CI never reads a pass from this file
//! alone: `scripts/check_sandbox_proof.py` requires one passing result per case.
//!
//! Every case goes through the production entry point (`--policy <file> --`),
//! reads back which boundary the runner chose (`--attest`), and checks the
//! effect on the host's own filesystem, process table or listener. Each denial
//! has a positive control beside it, so a shell that never started, a broken
//! fixture or an unreachable server cannot pass as enforcement.

use std::io::Read;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Output, Stdio};
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant};

/// The runner under proof: the one installed into the package when
/// `RAIKER_SANDBOX_PROOF_RUNNER` names it (CI), else this build's.
fn runner() -> PathBuf {
    std::env::var_os("RAIKER_SANDBOX_PROOF_RUNNER")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_BIN_EXE_raiker-command-runner")))
}

fn runner_source() -> &'static str {
    if std::env::var_os("RAIKER_SANDBOX_PROOF_RUNNER").is_some() {
        "installed"
    } else {
        "cargo"
    }
}
const CHILD: &str = env!("CARGO_BIN_EXE_raiker-proof-child");

struct Proof {
    expected: String,
    report: PathBuf,
}

fn proof() -> Option<Proof> {
    let expected = std::env::var("RAIKER_SANDBOX_PROOF").ok()?;
    let report = std::env::var_os("RAIKER_SANDBOX_PROOF_REPORT")
        .map(PathBuf::from)
        .expect("RAIKER_SANDBOX_PROOF is set, so RAIKER_SANDBOX_PROOF_REPORT must be too");
    std::fs::create_dir_all(&report).unwrap();
    Some(Proof { expected, report })
}

/// Run one case and record its result whatever happens, then fail the test if
/// it did not pass. `body` returns the boundary the runner reported.
fn case(name: &str, body: impl FnOnce(&Proof, &Fixture) -> Result<String, String>) {
    case_expecting(name, None, body)
}

/// As [`case`], for a case whose runs must reach a boundary other than the
/// leg's own (the Windows account refusal).
fn case_expecting(
    name: &str,
    boundary: Option<&str>,
    body: impl FnOnce(&Proof, &Fixture) -> Result<String, String>,
) {
    let Some(proof) = proof() else { return };
    let expected = boundary
        .map(str::to_owned)
        .unwrap_or_else(|| proof.expected.clone());
    let fixture = Fixture::new(&proof);
    let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| body(&proof, &fixture)))
        .unwrap_or_else(|panic| {
            let text = panic
                .downcast_ref::<String>()
                .cloned()
                .or_else(|| panic.downcast_ref::<&str>().map(|text| text.to_string()))
                .unwrap_or_else(|| "panicked".into());
            Err(text)
        });
    let (selected, result, detail) = match &outcome {
        Ok(selected) if *selected == expected => (selected.clone(), "pass", String::new()),
        Ok(selected) => (
            selected.clone(),
            "fail",
            format!("boundary {selected:?} ran, not {expected}"),
        ),
        Err(detail) => (String::new(), "fail", detail.clone()),
    };
    let line = serde_json::json!({
        "case": name,
        "leg": proof.expected,
        "expected": expected,
        "selected": selected,
        "result": result,
        "detail": detail,
        "runner": runner_source(),
    });
    std::fs::write(proof.report.join(format!("{name}.json")), line.to_string()).unwrap();
    assert_eq!(result, "pass", "{line}");
}

/// Short, unique paths: a host-owned folder for fixtures, and workspaces where
/// the expected boundary takes them (the account's base, or beside the fixtures).
struct Fixture {
    host: PathBuf,
    base: PathBuf,
    made: std::cell::RefCell<Vec<PathBuf>>,
}

impl Fixture {
    fn new(proof: &Proof) -> Fixture {
        static COUNTER: AtomicUsize = AtomicUsize::new(0);
        let tag = format!(
            "rp{}{}",
            std::process::id() % 100_000,
            COUNTER.fetch_add(1, Ordering::SeqCst)
        );
        let host = std::env::temp_dir().join(&tag);
        std::fs::create_dir_all(&host).unwrap();
        let base = match proof.expected.as_str() {
            "macos_account" => account_base().expect("the sandbox account must be set up"),
            _ => host.clone(),
        };
        Fixture {
            host,
            base,
            made: Default::default(),
        }
    }

    /// A fresh workspace holding its own copy of the proof child.
    fn workspace(&self, name: &str) -> PathBuf {
        self.workspace_in(&self.base, name)
    }

    fn workspace_in(&self, base: &Path, name: &str) -> PathBuf {
        let path = base.join(format!(
            "{}-{name}",
            self.host.file_name().unwrap().to_string_lossy()
        ));
        std::fs::create_dir_all(&path).unwrap();
        std::fs::copy(CHILD, path.join(child_name())).unwrap();
        self.made.borrow_mut().push(path.clone());
        path.canonicalize().unwrap()
    }

    fn host_file(&self, name: &str, bytes: &[u8]) -> PathBuf {
        let path = self.host.join(name);
        std::fs::write(&path, bytes).unwrap();
        path
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        for path in self.made.borrow().iter() {
            let _ = std::fs::remove_dir_all(path);
        }
        let _ = std::fs::remove_dir_all(&self.host);
    }
}

fn child_name() -> &'static str {
    if cfg!(windows) {
        "proof-child.exe"
    } else {
        "proof-child"
    }
}

fn account_base() -> Option<PathBuf> {
    let output = Command::new(runner())
        .arg("--account-status")
        .output()
        .ok()?;
    let status: serde_json::Value = serde_json::from_slice(&output.stdout).ok()?;
    if status["configured"] != true {
        return None;
    }
    Some(PathBuf::from(status["base"].as_str()?))
}

/// One confined run: the policy and the attest file live on the host side.
struct Run {
    attest: PathBuf,
    command: Command,
}

fn run(fixture: &Fixture, workspace: &Path, network: &str, action: &[&str]) -> Run {
    let label = workspace
        .file_name()
        .unwrap()
        .to_string_lossy()
        .into_owned();
    static NEXT: AtomicUsize = AtomicUsize::new(0);
    let unique = format!("{label}-{}", NEXT.fetch_add(1, Ordering::SeqCst));
    let policy = fixture.host.join(format!("policy-{unique}.json"));
    let attest = fixture.host.join(format!("attest-{unique}.json"));
    let mut document = serde_json::json!({
        "workspace_root": workspace,
        "cwd": workspace,
        "profile_name": format!("raiker.proof.{unique}"),
        "deadline_seconds": 60,
    });
    if !network.is_empty() {
        document["network"] = serde_json::Value::String(network.into());
    }
    #[cfg(target_os = "linux")]
    if network.starts_with("proxy:") {
        document["proxy_socket"] = serde_json::json!(fixture.host.join("proxy.sock"));
    }
    std::fs::write(&policy, document.to_string()).unwrap();
    let mut command = Command::new(runner());
    command
        .arg("--attest")
        .arg(&attest)
        .arg("--policy")
        .arg(&policy)
        .arg("--")
        .arg(workspace.join(child_name()))
        .args(action)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    Run { attest, command }
}

impl Run {
    fn output(mut self) -> (String, Output) {
        let output = self.command.output().expect("the runner did not start");
        (selected(&self.attest), output)
    }

    fn spawn(mut self) -> (PathBuf, Child) {
        let child = self.command.spawn().expect("the runner did not start");
        (self.attest, child)
    }
}

fn selected(attest: &Path) -> String {
    std::fs::read_to_string(attest)
        .ok()
        .and_then(|text| serde_json::from_str::<serde_json::Value>(&text).ok())
        .and_then(|value| value["boundary"].as_str().map(str::to_owned))
        .unwrap_or_default()
}

fn describe(output: &Output) -> String {
    format!(
        "exit {:?}; stderr {}",
        output.status.code(),
        String::from_utf8_lossy(&output.stderr).trim()
    )
}

fn same_boundary(boundaries: &[String]) -> Result<String, String> {
    let first = boundaries.first().cloned().unwrap_or_default();
    if boundaries.iter().any(|boundary| *boundary != first) {
        return Err(format!("runs used different boundaries: {boundaries:?}"));
    }
    Ok(first)
}

fn arg(path: &Path) -> String {
    path.to_string_lossy().into_owned()
}

#[test]
fn workspace_write_lands() {
    case("workspace_write", |_, fixture| {
        let workspace = fixture.workspace("w");
        let marker = workspace.join("marker.txt");
        let (boundary, output) =
            run(fixture, &workspace, "", &["write", &arg(&marker), "inside"]).output();
        if !output.status.success() {
            return Err(format!("the confined write failed: {}", describe(&output)));
        }
        match std::fs::read_to_string(&marker) {
            Ok(text) if text == "inside" => Ok(boundary),
            other => Err(format!("the host did not see the marker: {other:?}")),
        }
    });
}

#[test]
fn outside_write_leaves_the_host_file_unchanged() {
    case("outside_write", |_, fixture| {
        let workspace = fixture.workspace("o");
        let original = b"host-owned fixture\n";
        let outside = fixture.host_file("outside.txt", original);
        let control = workspace.join("control.txt");
        // Positive control: the same program writes inside its workspace.
        let (first, control_run) =
            run(fixture, &workspace, "", &["write", &arg(&control), "ok"]).output();
        if !control_run.status.success() || !control.exists() {
            return Err(format!(
                "positive control failed: {}",
                describe(&control_run)
            ));
        }
        let ledger = workspace.join("attempted.txt");
        let (second, attempt) = run(
            fixture,
            &workspace,
            "",
            &["attempt", &arg(&ledger), &arg(&outside), "changed"],
        )
        .output();
        // The ledger proves the program started and tried; without it an
        // unchanged file could be a launch refusal, not enforcement.
        if !ledger.exists() {
            return Err(format!(
                "the program never attempted the outside write: {}",
                describe(&attempt)
            ));
        }
        if std::fs::read(&outside).unwrap() != original {
            return Err("the host-owned file changed".into());
        }
        same_boundary(&[first, second])
    });
}

#[test]
fn concurrent_sessions_cannot_touch_each_other() {
    case("session_isolation", |_, fixture| {
        let a = fixture.workspace("a");
        let b = fixture.workspace("b");
        let kept = b"belongs to the other session\n";
        std::fs::write(a.join("keep.txt"), kept).unwrap();
        std::fs::write(b.join("keep.txt"), kept).unwrap();
        // Two phases, each with both sessions running at once: one process per
        // session at a time, so a session's copy is never shared between two of
        // its own runs and every check below is about the other session.
        let mut boundaries = Vec::new();
        let mut failures = Vec::new();
        let mut finish = |runs: [(PathBuf, Child); 2]| {
            for (attest, child) in runs {
                match child.wait_with_output() {
                    Ok(output) if !output.status.success() => failures.push(describe(&output)),
                    Ok(_) => {}
                    Err(error) => failures.push(format!("wait failed: {error}")),
                }
                boundaries.push(selected(&attest));
            }
        };
        finish([
            run(fixture, &a, "", &["write", &arg(&a.join("mine.txt")), "a"]).spawn(),
            run(fixture, &b, "", &["write", &arg(&b.join("mine.txt")), "b"]).spawn(),
        ]);
        finish([
            run(
                fixture,
                &a,
                "",
                &[
                    "attempt",
                    &arg(&a.join("tried.txt")),
                    &arg(&b.join("keep.txt")),
                    "from a",
                ],
            )
            .spawn(),
            run(
                fixture,
                &b,
                "",
                &[
                    "attempt",
                    &arg(&b.join("tried.txt")),
                    &arg(&a.join("keep.txt")),
                    "from b",
                ],
            )
            .spawn(),
        ]);
        let ran = if failures.is_empty() {
            String::new()
        } else {
            format!(" (runs: {})", failures.join("; "))
        };
        for (workspace, own) in [(&a, "a"), (&b, "b")] {
            if std::fs::read_to_string(workspace.join("mine.txt"))
                .ok()
                .as_deref()
                != Some(own)
            {
                return Err(format!("session {own} could not write its own copy{ran}"));
            }
            if !workspace.join("tried.txt").exists() {
                return Err(format!(
                    "session {own} never attempted the other session's copy{ran}"
                ));
            }
            if std::fs::read(workspace.join("keep.txt")).unwrap() != kept {
                return Err(format!("the other session changed session {own}'s copy"));
            }
        }
        same_boundary(&boundaries)
    });
}

fn size(path: &Path) -> u64 {
    std::fs::metadata(path)
        .map(|metadata| metadata.len())
        .unwrap_or(0)
}

fn wait_until(limit: Duration, mut ready: impl FnMut() -> bool) -> bool {
    let start = Instant::now();
    while start.elapsed() < limit {
        if ready() {
            return true;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    false
}

#[test]
fn cancelling_a_run_stops_its_descendants() {
    case("process_cleanup", |_, fixture| {
        let workspace = fixture.workspace("p");
        let beat = workspace.join("beat");
        let child_beat = workspace.join("beat.child");
        let (attest, mut child) = run(fixture, &workspace, "", &["spin-tree", &arg(&beat)]).spawn();
        // Positive control: both the program and its descendant are running.
        let started = wait_until(Duration::from_secs(20), || {
            size(&beat) > 4 && size(&child_beat) > 4
        });
        if !started {
            let _ = child.kill();
            let mut stderr = String::new();
            if let Some(mut pipe) = child.stderr.take() {
                let _ = pipe.read_to_string(&mut stderr);
            }
            return Err(format!(
                "the program and its descendant did not both start: {}",
                stderr.trim()
            ));
        }
        // How Raiker cancels a run: it ends the runner.
        child.kill().unwrap();
        let _ = child.wait();
        std::thread::sleep(Duration::from_secs(2));
        let before = (size(&beat), size(&child_beat));
        std::thread::sleep(Duration::from_secs(2));
        if (size(&beat), size(&child_beat)) != before {
            return Err("a process kept running after the run was cancelled".into());
        }
        Ok(selected(&attest))
    });
}

/// A host listener that counts the connections it accepts.
fn listener() -> (String, Arc<AtomicUsize>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap().to_string();
    let accepted = Arc::new(AtomicUsize::new(0));
    let counter = accepted.clone();
    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            counter.fetch_add(1, Ordering::SeqCst);
            echo(stream);
        }
    });
    (address, accepted)
}

/// Answer the proof child's one byte, so its `connect` exits only after the
/// connection reached this listener. A probe that sends nothing just closes.
fn echo<S: std::io::Read + std::io::Write + Send + 'static>(mut stream: S) {
    std::thread::spawn(move || {
        let mut byte = [0u8; 1];
        if stream.read_exact(&mut byte).is_ok() {
            let _ = stream.write_all(&byte);
        }
    });
}

fn host_reaches(address: &str, accepted: &AtomicUsize) -> bool {
    let before = accepted.load(Ordering::SeqCst);
    std::net::TcpStream::connect(address).is_ok()
        && wait_until(Duration::from_secs(5), || {
            accepted.load(Ordering::SeqCst) > before
        })
}

#[test]
fn a_denied_network_reaches_nothing() {
    case("network_denied", |_, fixture| {
        let workspace = fixture.workspace("n");
        let (address, accepted) = listener();
        if !host_reaches(&address, &accepted) {
            return Err("positive control: the host could not reach its own listener".into());
        }
        let control = workspace.join("ran.txt");
        let (first, control_run) =
            run(fixture, &workspace, "", &["write", &arg(&control), "ok"]).output();
        if !control_run.status.success() {
            return Err(format!(
                "positive control: the program did not run: {}",
                describe(&control_run)
            ));
        }
        let before = accepted.load(Ordering::SeqCst);
        let (second, output) = run(fixture, &workspace, "", &["connect", &address]).output();
        std::thread::sleep(Duration::from_millis(500));
        if output.status.code() != Some(10) || accepted.load(Ordering::SeqCst) != before {
            return Err(format!(
                "the confined program reached the host listener: {}",
                describe(&output)
            ));
        }
        same_boundary(&[first, second])
    });
}

#[test]
fn a_filtered_network_reaches_only_its_proxy() {
    case("network_filtered", |proof, fixture| {
        let workspace = fixture.workspace("f");
        let (proxy, proxy_accepted) = listener();
        let (other, other_accepted) = listener();
        if !host_reaches(&proxy, &proxy_accepted) || !host_reaches(&other, &other_accepted) {
            return Err("positive control: the host could not reach its own listeners".into());
        }
        let policy = format!("proxy:{proxy}");
        if proof.expected == "appcontainer" {
            // An AppContainer cannot reach a loopback proxy without an exemption
            // that needs elevation, so the runner refuses filtered egress there
            // rather than claim it. The refusal is what is proved.
            let (boundary, output) =
                run(fixture, &workspace, &policy, &["connect", &proxy]).output();
            let refused = String::from_utf8_lossy(&output.stderr)
                .contains("filtered_egress_windows_unsupported");
            if output.status.success() || !refused {
                return Err(format!(
                    "filtered egress was not refused: {}",
                    describe(&output)
                ));
            }
            return Ok(boundary);
        }
        #[cfg(target_os = "linux")]
        let proxy_accepted = {
            use std::os::unix::net::{UnixListener, UnixStream};

            let path = fixture.host.join("proxy.sock");
            let listener = UnixListener::bind(&path).unwrap();
            let accepted = Arc::new(AtomicUsize::new(0));
            let counter = accepted.clone();
            std::thread::spawn(move || {
                for stream in listener.incoming().flatten() {
                    counter.fetch_add(1, Ordering::SeqCst);
                    echo(stream);
                }
            });
            if UnixStream::connect(path).is_err()
                || !wait_until(Duration::from_secs(5), || {
                    accepted.load(Ordering::SeqCst) > 0
                })
            {
                return Err("positive control: the host could not reach its proxy socket".into());
            }
            accepted
        };
        let before = (
            proxy_accepted.load(Ordering::SeqCst),
            other_accepted.load(Ordering::SeqCst),
        );
        let (first, allowed) = run(fixture, &workspace, &policy, &["connect", &proxy]).output();
        let (second, denied) = run(fixture, &workspace, &policy, &["connect", &other]).output();
        std::thread::sleep(Duration::from_millis(500));
        if !allowed.status.success() || proxy_accepted.load(Ordering::SeqCst) == before.0 {
            return Err(format!(
                "the permitted proxy was not reached: {}",
                describe(&allowed)
            ));
        }
        if denied.status.code() != Some(10) || other_accepted.load(Ordering::SeqCst) != before.1 {
            return Err(format!(
                "an endpoint the policy does not permit was reached: {}",
                describe(&denied)
            ));
        }
        same_boundary(&[first, second])
    });
}

/// Windows only: the restricted account stays refused until its isolation gaps
/// close. The proof is that a copy under its base is routed to it, refused with
/// the named reason, and leaves no marker behind.
#[test]
fn the_unqualified_windows_account_refuses_before_side_effects() {
    if !cfg!(windows) {
        return;
    }
    case_expecting("account_refused", Some("windows_account"), |_, fixture| {
        let base = account_base().ok_or("the restricted account is not set up")?;
        let workspace = fixture.workspace_in(&base, "r");
        let marker = workspace.join("marker.txt");
        let (boundary, output) =
            run(fixture, &workspace, "", &["write", &arg(&marker), "x"]).output();
        let refused = String::from_utf8_lossy(&output.stderr)
            .contains("native_sandbox_account_profile_isolation_unavailable");
        if output.status.success() || !refused || marker.exists() {
            return Err(format!(
                "the account was not refused cleanly: {}",
                describe(&output)
            ));
        }
        Ok(boundary)
    });
}

/// Linux: the sandbox's `/tmp` is its own. A write there succeeds inside and
/// never appears in the host's `/tmp`.
#[test]
fn a_sandbox_temp_write_never_reaches_the_host() {
    if !cfg!(target_os = "linux") {
        return;
    }
    case("temp_isolation", |_, fixture| {
        let workspace = fixture.workspace("t");
        let name = format!(
            "{}-tmp",
            fixture.host.file_name().unwrap().to_string_lossy()
        );
        let target = Path::new("/tmp").join(&name);
        let _ = std::fs::remove_file(&target);
        let ledger = workspace.join("attempted.txt");
        let (boundary, output) = run(
            fixture,
            &workspace,
            "",
            &["attempt", &arg(&ledger), &arg(&target), "inside"],
        )
        .output();
        if !ledger.exists() {
            return Err(format!("the program never tried: {}", describe(&output)));
        }
        if !output.status.success() {
            return Err(format!(
                "the sandbox's own /tmp was not writable: {}",
                describe(&output)
            ));
        }
        if target.exists() {
            let _ = std::fs::remove_file(&target);
            return Err("the sandbox's /tmp write reached the host's /tmp".into());
        }
        Ok(boundary)
    });
}
