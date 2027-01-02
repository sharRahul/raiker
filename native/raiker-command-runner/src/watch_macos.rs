//! Ends everything a plain Seatbelt run started.
//!
//! macOS has no PID namespace or job object, so a command that calls
//! `setsid()` leaves the run's process group and would outlive it. The runner
//! starts this watcher beside each run. It follows the run's processes by
//! parent and by process group, sums their memory, and ends whatever is left
//! once the runner finishes or dies, a hard kill included: the watcher's stdin
//! is a pipe only the runner holds, and the kernel closes it either way.
//!
//! This is supervision, not containment. A process that detaches and loses its
//! parent between two looks is missed, so the probe never reports
//! `descendant_reaped` as enforced here. Such a process keeps the sandbox it
//! started in: no network, and no files beyond its copy.

use std::collections::HashMap;
use std::io::{Read, Write};
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

/// `PROC_PGRP_ONLY` and `PROC_PPID_ONLY` from `<sys/proc_info.h>`.
const PROC_PGRP_ONLY: u32 = 2;
const PROC_PPID_ONLY: u32 = 6;
const LOOK_EVERY_MS: libc::c_int = 20;
const ENDING_TAKES_AT_MOST: Duration = Duration::from_secs(3);

pub struct Watch(Child);

impl Watch {
    /// Start watching this process's descendants. Returns once the watcher is
    /// looking, so nothing the command does can come before it.
    pub fn start(max_memory_bytes: u64) -> Result<Watch, String> {
        let failure = "native_sandbox_watch_failed";
        let current = std::env::current_exe().map_err(|_| "native_sandbox_runner_unreadable")?;
        let mut command = Command::new(current);
        command
            .arg("--watch-run")
            .arg(std::process::id().to_string())
            .arg(max_memory_bytes.to_string())
            .stdin(Stdio::piped())
            .stdout(Stdio::piped());
        // SAFETY: `setsid` is async-signal-safe. Out of the runner's group, the
        // watcher survives the group kill that stops a run.
        unsafe {
            command.pre_exec(|| {
                if libc::setsid() < 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let mut child = command.spawn().map_err(|_| failure)?;
        let mut ready = [0u8; 1];
        let started = child
            .stdout
            .take()
            .is_some_and(|mut output| output.read_exact(&mut ready).is_ok());
        let watch = Watch(child);
        if started {
            Ok(watch)
        } else {
            Err(failure.into())
        }
    }
}

impl Drop for Watch {
    /// The run is over: close the pipe and wait until its processes are gone.
    fn drop(&mut self) {
        drop(self.0.stdin.take());
        let _ = self.0.wait();
    }
}

/// `--watch-run <runner pid> <memory limit>`, started by [`Watch::start`].
pub fn run(runner: i32, max_memory_bytes: u64) -> Result<i32, String> {
    let mut tree = Tree::of(runner).ok_or("runner_arguments_invalid")?;
    let mut stdout = std::io::stdout();
    stdout
        .write_all(b"r")
        .and_then(|()| stdout.flush())
        .map_err(|_| "native_sandbox_watch_failed")?;
    loop {
        tree.look();
        if tree.footprint() > max_memory_bytes {
            let line =
                serde_json::json!({"raiker_runner_notice": "native_sandbox_memory_limit_exceeded"});
            let _ = writeln!(std::io::stderr(), "{line}");
            tree.end();
        }
        let mut input = libc::pollfd {
            fd: 0,
            events: libc::POLLIN,
            revents: 0,
        };
        // SAFETY: one valid `pollfd`, as the count says.
        if unsafe { libc::poll(&mut input, 1, LOOK_EVERY_MS) } > 0 {
            break;
        }
    }
    tree.end();
    Ok(0)
}

/// The runner's descendants, each by pid and start time: a pid alone could be
/// someone else's process by the time it is signalled.
struct Tree {
    runner: i32,
    seen: HashMap<i32, (u64, u64)>,
}

impl Tree {
    fn of(runner: i32) -> Option<Tree> {
        started(runner).map(|_| Tree {
            runner,
            seen: HashMap::new(),
        })
    }

    /// Add every new descendant, and forget those that left nothing behind.
    fn look(&mut self) {
        let own = std::process::id() as i32;
        let mut pending: Vec<i32> = vec![self.runner];
        pending.extend(self.seen.keys());
        while let Some(pid) = pending.pop() {
            let mut related = pids(PROC_PPID_ONLY, pid);
            // The runner's own group may hold whoever started it.
            if pid != self.runner {
                related.extend(pids(PROC_PGRP_ONLY, pid));
            }
            for found in related {
                if found == own || found == self.runner || self.seen.contains_key(&found) {
                    continue;
                }
                if let Some(start) = started(found) {
                    self.seen.insert(found, start);
                    pending.push(found);
                }
            }
        }
        self.seen.retain(|pid, start| match started(*pid) {
            Some(now) => now == *start,
            // Gone, but its group still names processes of this run.
            None => !pids(PROC_PGRP_ONLY, *pid).is_empty(),
        });
    }

    fn living(&self) -> Vec<i32> {
        self.seen
            .iter()
            .filter(|(pid, start)| started(**pid) == Some(**start))
            .map(|(pid, _)| *pid)
            .collect()
    }

    /// Physical footprint, the figure Activity Monitor shows as Memory.
    fn footprint(&self) -> u64 {
        self.living().into_iter().map(footprint).sum()
    }

    /// Kill until a look finds nothing: a process may start another meanwhile.
    fn end(&mut self) {
        let until = Instant::now() + ENDING_TAKES_AT_MOST;
        loop {
            self.look();
            let living = self.living();
            if living.is_empty() || Instant::now() >= until {
                return;
            }
            for pid in living {
                // SAFETY: plain syscall on a pid whose start time was just checked.
                unsafe { libc::kill(pid, libc::SIGKILL) };
            }
            std::thread::sleep(Duration::from_millis(5));
        }
    }
}

/// When *pid* started, or `None` once it has exited (a zombie included).
fn started(pid: i32) -> Option<(u64, u64)> {
    // SAFETY: `proc_bsdinfo` is plain data, and the size passed is its own.
    let mut info: libc::proc_bsdinfo = unsafe { std::mem::zeroed() };
    let size = size_of::<libc::proc_bsdinfo>() as libc::c_int;
    let read = unsafe {
        libc::proc_pidinfo(
            pid,
            libc::PROC_PIDTBSDINFO,
            0,
            &mut info as *mut _ as *mut libc::c_void,
            size,
        )
    };
    (read == size && info.pbi_status != libc::SZOMB)
        .then_some((info.pbi_start_tvsec, info.pbi_start_tvusec))
}

fn pids(kind: u32, of: i32) -> Vec<i32> {
    let mut found = vec![0i32; 4096];
    // SAFETY: the buffer is valid for the byte length passed.
    let bytes = unsafe {
        libc::proc_listpids(
            kind,
            of as u32,
            found.as_mut_ptr() as *mut libc::c_void,
            (found.len() * size_of::<i32>()) as libc::c_int,
        )
    };
    found.truncate(usize::try_from(bytes).unwrap_or(0) / size_of::<i32>());
    found.retain(|pid| *pid > 0);
    found
}

fn footprint(pid: i32) -> u64 {
    // SAFETY: `rusage_info_v2` is plain data of the flavor named.
    let mut info: libc::rusage_info_v2 = unsafe { std::mem::zeroed() };
    let result = unsafe {
        libc::proc_pid_rusage(
            pid,
            libc::RUSAGE_INFO_V2,
            &mut info as *mut _ as *mut libc::rusage_info_t,
        )
    };
    if result == 0 {
        info.ri_phys_footprint
    } else {
        0
    }
}

/// How many processes the owner has now. `RLIMIT_NPROC` counts all of them,
/// so a run's own limit has to be added to this.
pub fn owner_processes() -> u64 {
    const PROC_UID_ONLY: u32 = 4;
    pids(PROC_UID_ONLY, unsafe { libc::getuid() } as i32).len() as u64
}
