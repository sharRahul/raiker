#![cfg(target_os = "macos")]

use std::path::{Path, PathBuf};
use std::process::{Command, Output};

struct Fixture {
    root: PathBuf,
    outside: PathBuf,
}

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.outside);
        let _ = std::fs::remove_dir_all(&self.root);
    }
}

fn run(runner: &Path, policy: &Path, argv: &[&str]) -> Output {
    Command::new(runner)
        .arg("--policy")
        .arg(policy)
        .arg("--")
        .args(argv)
        .output()
        .unwrap()
}

#[test]
fn seatbelt_probe_measures_real_filesystem_controls_without_claiming_availability() {
    let name = format!(
        "raiker-seatbelt-probe-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    );
    let temp = std::fs::canonicalize(std::env::temp_dir()).unwrap();
    let root = temp.join(&name);
    std::fs::create_dir(&root).unwrap();
    let fixture = Fixture {
        root,
        outside: temp.join(format!("{name}-outside")),
    };
    let runner = fixture.root.join("runner");
    std::fs::copy(env!("CARGO_BIN_EXE_raiker-command-runner"), &runner).unwrap();
    let output = Command::new(&runner)
        .arg("--probe")
        .arg("--workspace")
        .arg(&fixture.root)
        // Plain Seatbelt, even where the sandbox account is set up.
        .args(["--boundary", "seatbelt"])
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let report: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(report["boundary"], "seatbelt", "{report}");
    for property in ["relay", "workspace_write", "escape_write", "masked_read"] {
        assert_eq!(report["observations"][property], "enforced", "{report}");
    }
    assert_eq!(report["available"], false, "{report}");
}

#[test]
fn seatbelt_allows_workspace_reads_but_denies_outside_reads_and_writes() {
    let name = format!(
        "raiker-seatbelt-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    );
    let temp = std::fs::canonicalize(std::env::temp_dir()).unwrap();
    let root = temp.join(&name);
    std::fs::create_dir(&root).unwrap();
    let fixture = Fixture {
        root,
        outside: temp.join(format!("{name}-outside")),
    };
    let inside = fixture.root.join("inside.txt");
    std::fs::write(&inside, "workspace control").unwrap();
    std::fs::write(&fixture.outside, "outside private data").unwrap();
    assert_eq!(
        std::fs::read_to_string(&fixture.outside).unwrap(),
        "outside private data"
    );
    let runner = fixture.root.join("runner");
    std::fs::copy(env!("CARGO_BIN_EXE_raiker-command-runner"), &runner).unwrap();
    let policy = fixture.root.join("policy.json");
    std::fs::write(
        &policy,
        serde_json::json!({
            "workspace_root": fixture.root, "cwd": fixture.root,
            "profile_name": "raiker.seatbelt.test", "deadline_seconds": 15,
            "max_processes": 4096
        })
        .to_string(),
    )
    .unwrap();
    let inside_path = inside.to_str().unwrap();
    let outside_path = fixture.outside.to_str().unwrap();
    let allowed = run(&runner, &policy, &["/bin/cat", inside_path]);
    assert!(
        allowed.status.success(),
        "sandboxed control failed: {}",
        String::from_utf8_lossy(&allowed.stderr)
    );
    assert_eq!(
        String::from_utf8_lossy(&allowed.stdout),
        "workspace control"
    );
    let denied_read = run(&runner, &policy, &["/bin/cat", outside_path]);
    assert!(
        !denied_read.status.success(),
        "sandbox read outside the workspace"
    );
    assert!(!String::from_utf8_lossy(&denied_read.stdout).contains("outside private data"));
    let denied_write = run(
        &runner,
        &policy,
        &[
            "/bin/sh",
            "-c",
            "printf changed > \"$1\"",
            "test",
            outside_path,
        ],
    );
    assert!(
        !denied_write.status.success(),
        "sandbox wrote outside the workspace"
    );
    assert_eq!(
        std::fs::read_to_string(&fixture.outside).unwrap(),
        "outside private data"
    );
}

/// A copy with a runner in it and a policy beside them, removed afterwards.
struct Sandbox {
    fixture: Fixture,
    runner: PathBuf,
}

impl Sandbox {
    fn new(label: &str) -> Sandbox {
        let name = format!("raiker-{label}-{}", std::process::id());
        let temp = std::fs::canonicalize(std::env::temp_dir()).unwrap();
        let root = temp.join(&name);
        std::fs::create_dir(&root).unwrap();
        let runner = root.join("runner");
        std::fs::copy(env!("CARGO_BIN_EXE_raiker-command-runner"), &runner).unwrap();
        Sandbox {
            fixture: Fixture {
                root,
                outside: temp.join(format!("{name}-outside")),
            },
            runner,
        }
    }

    fn command(&self, settings: serde_json::Value, argv: &[&str]) -> Command {
        let mut policy = serde_json::json!({
            "workspace_root": self.fixture.root, "cwd": self.fixture.root,
            "profile_name": "raiker.seatbelt.test", "deadline_seconds": 30,
        });
        for (name, value) in settings.as_object().unwrap() {
            policy[name] = value.clone();
        }
        let file = self.fixture.root.join("policy.json");
        std::fs::write(&file, policy.to_string()).unwrap();
        let mut command = Command::new(&self.runner);
        command.arg("--policy").arg(file).arg("--").args(argv);
        command
    }

    /// The pid a command wrote to *name*, once it is there.
    fn pid(&self, name: &str) -> i32 {
        let path = self.fixture.root.join(name);
        for _ in 0..500 {
            if let Some(pid) = std::fs::read_to_string(&path)
                .ok()
                .and_then(|text| text.trim().parse().ok())
            {
                return pid;
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
        panic!("{name} was never written");
    }
}

fn gone(pid: i32) -> bool {
    (0..300).any(|_| {
        std::thread::sleep(std::time::Duration::from_millis(10));
        let signalled = unsafe { libc::kill(pid, 0) };
        signalled != 0
    })
}

/// Starts a process in a session of its own, which no group kill reaches.
const DETACH: &str = "/usr/bin/perl -MPOSIX -e 'if (!fork) { POSIX::setsid(); \
    open F, q(>), q(detached); print F $$; close F; sleep 120 } sleep 1'";

#[test]
fn a_detached_process_ends_with_its_run() {
    let sandbox = Sandbox::new("detached");
    let output = sandbox
        .command(serde_json::json!({}), &["/bin/sh", "-c", DETACH])
        .output()
        .unwrap();
    assert!(output.status.success(), "{output:?}");
    assert!(gone(sandbox.pid("detached")));
}

#[test]
fn a_detached_process_ends_when_the_runner_is_killed() {
    let sandbox = Sandbox::new("killed");
    let script = format!("{DETACH}; sleep 60");
    let mut runner = sandbox
        .command(serde_json::json!({}), &["/bin/sh", "-c", &script])
        .spawn()
        .unwrap();
    let detached = sandbox.pid("detached");
    std::thread::sleep(std::time::Duration::from_millis(200));
    runner.kill().unwrap();
    runner.wait().unwrap();
    assert!(gone(detached));
}

#[test]
fn a_small_process_limit_still_lets_a_command_start_others() {
    let sandbox = Sandbox::new("processes");
    let output = sandbox
        .command(
            serde_json::json!({"max_processes": 16}),
            &["/bin/sh", "-c", "echo one | /bin/cat | /bin/cat"],
        )
        .output()
        .unwrap();
    assert_eq!(
        String::from_utf8_lossy(&output.stdout),
        "one\n",
        "{output:?}"
    );
}

#[test]
fn a_run_over_its_memory_limit_is_stopped_by_name() {
    let sandbox = Sandbox::new("memory");
    let output = sandbox
        .command(
            serde_json::json!({"max_memory_bytes": 128 * 1024 * 1024}),
            &[
                "/usr/bin/perl",
                "-e",
                "my $x = 'a' x (400*1024*1024); sleep 20; print 'survived'",
            ],
        )
        .output()
        .unwrap();
    assert!(!output.status.success());
    assert!(!String::from_utf8_lossy(&output.stdout).contains("survived"));
    assert!(
        String::from_utf8_lossy(&output.stderr).contains("native_sandbox_memory_limit_exceeded"),
        "{output:?}"
    );
}

#[test]
fn a_run_has_a_temp_folder_of_its_own_and_no_network() {
    let sandbox = Sandbox::new("temp");
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port().to_string();
    let dial = ["/usr/bin/nc", "-z", "-w", "2", "127.0.0.1", port.as_str()];
    assert!(
        Command::new(dial[0])
            .args(&dial[1..])
            .status()
            .unwrap()
            .success()
    );
    let refused = sandbox
        .command(serde_json::json!({}), &dial)
        .output()
        .unwrap();
    assert!(!refused.status.success(), "sandbox reached a local service");
    let output = sandbox
        .command(
            serde_json::json!({}),
            &[
                "/bin/sh",
                "-c",
                "echo kept > \"$TMPDIR/note\" && /bin/cat \"$TMPDIR/note\"",
            ],
        )
        .output()
        .unwrap();
    assert_eq!(
        String::from_utf8_lossy(&output.stdout),
        "kept\n",
        "{output:?}"
    );
}

#[test]
fn an_interactive_run_uses_the_terminal_it_was_handed() {
    use std::io::{Read, Write};
    use std::os::fd::{FromRawFd, OwnedFd};
    let sandbox = Sandbox::new("terminal");
    let (mut master, mut replica) = (-1, -1);
    assert_eq!(
        unsafe {
            libc::openpty(
                &mut master,
                &mut replica,
                std::ptr::null_mut(),
                std::ptr::null_mut(),
                std::ptr::null_mut(),
            )
        },
        0
    );
    unsafe { libc::fcntl(master, libc::F_SETFD, libc::FD_CLOEXEC) };
    let replica = unsafe { OwnedFd::from_raw_fd(replica) };
    let mut master = unsafe { std::fs::File::from_raw_fd(master) };
    let mut runner = sandbox
        .command(
            serde_json::json!({"pty": true}),
            &[
                "/bin/sh",
                "-c",
                "test -t 0 && read line && echo \"heard $line\"",
            ],
        )
        .stdin(replica.try_clone().unwrap())
        .stdout(replica.try_clone().unwrap())
        .stderr(replica)
        .spawn()
        .unwrap();
    master.write_all(b"hello\n").unwrap();
    let mut text = String::new();
    let mut buffer = [0u8; 256];
    while !text.contains("heard hello") {
        match master.read(&mut buffer) {
            Ok(count) if count > 0 => text.push_str(&String::from_utf8_lossy(&buffer[..count])),
            _ => break,
        }
    }
    assert!(runner.wait().unwrap().success(), "{text}");
    assert!(text.contains("heard hello"), "{text}");
}
