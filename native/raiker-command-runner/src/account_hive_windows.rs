//! Elevated registry-hive reset for the pool accounts (SB-1).
//!
//! The profile scrub runs as the account and empties every per-user key it
//! can. One key it cannot: `Software\Microsoft\SystemCertificates\Root\
//! ProtectedRoots`, which Cryptographic Services creates under the account's
//! own name and then locks against it. The scrub keeps it only in that
//! service shape — but an account that created the key *before* the service
//! did could give it that shape itself and carry its one value between tasks.
//!
//! Setup closes that window. Elevated, it signs each pool account in for a
//! moment (so Windows loads its hive the usual way, creating its profile on
//! the first sign-in), deletes whatever `ProtectedRoots` holds
//! and recreates it empty, owned by the account, protected, writable only by
//! the service. From then on the key always exists with that provenance, and
//! the account can neither delete it nor write it, so it can never stand in a
//! key of its own making. `--reset-account-hives` repeats the reset alone.

use super::*;
use windows_sys::Win32::Security::Authorization::{
    ConvertStringSecurityDescriptorToSecurityDescriptorW, SDDL_REVISION_1,
};
use windows_sys::Win32::Security::OWNER_SECURITY_INFORMATION;
use windows_sys::Win32::Security::{
    AdjustTokenPrivileges, LUID_AND_ATTRIBUTES, LookupPrivilegeValueW, SE_PRIVILEGE_ENABLED,
    SECURITY_ATTRIBUTES, TOKEN_ADJUST_PRIVILEGES, TOKEN_PRIVILEGES,
};
use windows_sys::Win32::Storage::FileSystem::{READ_CONTROL, WRITE_DAC, WRITE_OWNER};
use windows_sys::Win32::System::Registry::{
    HKEY, HKEY_USERS, KEY_ALL_ACCESS, REG_OPTION_NON_VOLATILE, RegCloseKey, RegCreateKeyExW,
    RegEnumKeyExW, RegOpenKeyExW, RegQueryValueExW,
};

/// The parent of the service-held key, below the account's hive root.
pub const ROOT_STORE: &str = "Software\\Microsoft\\SystemCertificates\\Root";
/// The service-held key's own name.
pub const PROTECTED_ROOTS: &str = "ProtectedRoots";
/// The capability SID Windows grants read on the certificate store.
const CERTIFICATES_CAPABILITY: &str = "S-1-15-3-9";

/// The descriptor Cryptographic Services gives `ProtectedRoots`, for the
/// account *account*: owned by it, protected, read for it and for certificate
/// apps, full control for the service alone. The `OWNER RIGHTS` entry limits
/// the owner to read: without it, owning the key would let the account change
/// its access list.
pub fn protected_roots_sddl(account: &str) -> String {
    let service = super::isolation::CRYPTSVC_SID;
    format!(
        "O:{account}D:P(A;CI;KR;;;OW)(A;CI;KR;;;{account})(A;CI;KA;;;{service})(A;CI;KR;;;{CERTIFICATES_CAPABILITY})"
    )
}

/// Enable *names* on the runner's own token; every one must be granted.
fn enable_privileges(names: &[&str]) -> Result<(), String> {
    let mut token: HANDLE = null_mut();
    if unsafe { OpenProcessToken(GetCurrentProcess(), TOKEN_ADJUST_PRIVILEGES, &mut token) } == 0 {
        return Err("native_sandbox_account_hive_privilege_failed:token".into());
    }
    let result = names.iter().try_for_each(|name| {
        let wide_name = wide(name);
        let mut privileges = TOKEN_PRIVILEGES {
            PrivilegeCount: 1,
            Privileges: [LUID_AND_ATTRIBUTES {
                Luid: unsafe { std::mem::zeroed() },
                Attributes: SE_PRIVILEGE_ENABLED,
            }],
        };
        if unsafe {
            LookupPrivilegeValueW(
                null(),
                wide_name.as_ptr(),
                &mut privileges.Privileges[0].Luid,
            )
        } == 0
        {
            return Err(format!(
                "native_sandbox_account_hive_privilege_failed:{name}"
            ));
        }
        let adjusted =
            unsafe { AdjustTokenPrivileges(token, 0, &privileges, 0, null_mut(), null_mut()) };
        // ERROR_NOT_ALL_ASSIGNED (1300) arrives with a nonzero return.
        let code = unsafe { windows_sys::Win32::Foundation::GetLastError() };
        if adjusted == 0 || code == 1300 {
            return Err(format!(
                "native_sandbox_account_hive_privilege_failed:{name}"
            ));
        }
        Ok(())
    });
    unsafe { CloseHandle(token) };
    result
}

/// An open registry key, closed on drop.
struct Key(HKEY);

impl Drop for Key {
    fn drop(&mut self) {
        unsafe { RegCloseKey(self.0) };
    }
}

/// Make Administrators the owner of *name* below *parent* (the take-ownership
/// privilege) and then give it an access list that lets them delete it.
fn unlock_for_delete(parent: HKEY, name: &[u16]) -> Result<(), String> {
    use windows_sys::Win32::Security::Authorization::{SE_REGISTRY_KEY, SetSecurityInfo};
    use windows_sys::Win32::Security::{GetSecurityDescriptorDacl, GetSecurityDescriptorOwner};
    let descriptor = Descriptor::from_sddl("O:BAD:P(A;CI;KA;;;BA)")?;
    let mut owner: PSID = null_mut();
    let mut dacl: *mut ACL = null_mut();
    let (mut present, mut defaulted) = (0i32, 0i32);
    unsafe {
        GetSecurityDescriptorOwner(descriptor.0, &mut owner, &mut defaulted);
        GetSecurityDescriptorDacl(descriptor.0, &mut present, &mut dacl, &mut defaulted);
    }
    for (access, information, owner, dacl) in [
        (WRITE_OWNER, OWNER_SECURITY_INFORMATION, owner, null_mut()),
        (
            WRITE_DAC,
            DACL_SECURITY_INFORMATION | PROTECTED_DACL,
            null_mut(),
            dacl,
        ),
    ] {
        let mut key: HKEY = null_mut();
        // The key itself, never what a link would send the privileged write to.
        let opened = unsafe {
            RegOpenKeyExW(
                parent,
                name.as_ptr(),
                REG_OPTION_OPEN_LINK,
                access,
                &mut key,
            )
        };
        if opened != 0 {
            return Err(format!(
                "native_sandbox_account_hive_unlock_failed:open{opened}"
            ));
        }
        let written = unsafe {
            SetSecurityInfo(
                key as HANDLE,
                SE_REGISTRY_KEY,
                information,
                owner,
                null_mut(),
                dacl,
                null(),
            )
        };
        unsafe { RegCloseKey(key) };
        if written != 0 {
            return Err(format!(
                "native_sandbox_account_hive_unlock_failed:{written}"
            ));
        }
    }
    Ok(())
}

/// A self-relative descriptor parsed from SDDL, freed on drop.
struct Descriptor(PSECURITY_DESCRIPTOR);

impl Descriptor {
    fn from_sddl(sddl: &str) -> Result<Descriptor, String> {
        let text = wide(sddl);
        let mut raw: PSECURITY_DESCRIPTOR = null_mut();
        if unsafe {
            ConvertStringSecurityDescriptorToSecurityDescriptorW(
                text.as_ptr(),
                SDDL_REVISION_1,
                &mut raw,
                null_mut(),
            )
        } == 0
        {
            return Err("native_sandbox_account_hive_descriptor_failed".into());
        }
        Ok(Descriptor(raw))
    }
}

impl Drop for Descriptor {
    fn drop(&mut self) {
        unsafe { LocalFree(self.0 as HLOCAL) };
    }
}

/// `REG_OPTION_OPEN_LINK`: open a registry link as itself, not its target.
const REG_OPTION_OPEN_LINK: u32 = 0x8;
/// `REG_LINK`, the type of a link's `SymbolicLinkValue`.
const REG_LINK: u32 = 6;

/// Whether the key *key* (opened with `REG_OPTION_OPEN_LINK`) is a link.
fn is_link(key: HKEY) -> bool {
    let name = wide("SymbolicLinkValue");
    let mut kind = 0u32;
    let mut size = 0u32;
    let read =
        unsafe { RegQueryValueExW(key, name.as_ptr(), null(), &mut kind, null_mut(), &mut size) };
    // ERROR_MORE_DATA (234) also reports the value's type.
    (read == 0 || read == 234) && kind == REG_LINK
}

/// Open (or create) *path* below *hive* one key at a time, each opened as
/// itself and refused if it is a link: the account owns its hive, and a link
/// it planted on the path must not steer the privileged writes that follow.
fn open_path_without_links(hive: HKEY, path: &str) -> Result<Key, String> {
    const KEY_ALL: u32 = KEY_ALL_ACCESS;
    let mut current: Option<Key> = None;
    for part in path.split('\\') {
        let parent = current.as_ref().map_or(hive, |key| key.0);
        let name = wide(part);
        let mut key: HKEY = null_mut();
        let mut opened = unsafe {
            RegOpenKeyExW(
                parent,
                name.as_ptr(),
                REG_OPTION_OPEN_LINK,
                KEY_ALL,
                &mut key,
            )
        };
        if opened == 2 {
            // Missing: create it, and accept only a key this call created.
            // Had a link appeared at the name meanwhile, the create would
            // follow it and report an existing key, which is refused.
            let mut disposition = 0u32;
            opened = unsafe {
                RegCreateKeyExW(
                    parent,
                    name.as_ptr(),
                    0,
                    null(),
                    REG_OPTION_NON_VOLATILE,
                    KEY_ALL,
                    null(),
                    &mut key,
                    &mut disposition,
                )
            };
            if opened == 0 && disposition != 1 {
                unsafe { RegCloseKey(key) };
                return Err(format!("native_sandbox_account_hive_key_raced:{part}"));
            }
            // A link raced in at the name would have sent the create to its
            // target: the new key must sit exactly at parent\\part.
            if opened == 0 {
                let expected = format!("{}\\{part}", key_name(parent)?);
                let actual = key_name(key);
                if !actual
                    .as_deref()
                    .is_ok_and(|name| name.eq_ignore_ascii_case(&expected))
                {
                    unsafe { RegCloseKey(key) };
                    return Err(format!("native_sandbox_account_hive_key_raced:{part}"));
                }
            }
        }
        if opened != 0 {
            return Err(format!(
                "native_sandbox_account_hive_key_failed:{opened}:{part}"
            ));
        }
        let key = Key(key);
        if is_link(key.0) {
            return Err(format!("native_sandbox_account_hive_link_refused:{part}"));
        }
        current = Some(key);
    }
    current.ok_or_else(|| "native_sandbox_account_hive_key_failed:empty".into())
}

#[link(name = "ntdll")]
unsafe extern "system" {
    /// Deletes the key behind *key* itself; no name is resolved again.
    fn NtDeleteKey(key: HANDLE) -> i32;
    fn NtQueryKey(
        key: HANDLE,
        class: u32,
        information: *mut core::ffi::c_void,
        length: u32,
        result: *mut u32,
    ) -> i32;
}

/// The full native name of the key behind *key* (`KeyNameInformation`).
fn key_name(key: HKEY) -> Result<String, String> {
    let mut buffer = vec![0u32; 1024];
    let mut size = 0u32;
    let status = unsafe {
        NtQueryKey(
            key as HANDLE,
            3, // KeyNameInformation
            buffer.as_mut_ptr().cast(),
            (buffer.len() * 4) as u32,
            &mut size,
        )
    };
    if status != 0 {
        return Err(format!(
            "native_sandbox_account_hive_key_name_failed:{status:#x}"
        ));
    }
    let bytes = buffer[0] as usize;
    let units =
        unsafe { std::slice::from_raw_parts(buffer.as_ptr().add(1).cast::<u16>(), bytes / 2) };
    Ok(String::from_utf16_lossy(units))
}

/// The names of *key*'s subkeys.
fn subkeys(key: HKEY, label: &str) -> Result<Vec<String>, String> {
    let mut names = Vec::new();
    loop {
        let mut buffer = [0u16; 256];
        let mut length = buffer.len() as u32;
        let read = unsafe {
            RegEnumKeyExW(
                key,
                names.len() as u32,
                buffer.as_mut_ptr(),
                &mut length,
                null(),
                null_mut(),
                null_mut(),
                null_mut(),
            )
        };
        if read == 259 {
            return Ok(names);
        }
        if read != 0 {
            return Err(format!(
                "native_sandbox_account_hive_key_failed:{read}:{label}"
            ));
        }
        names.push(String::from_utf16_lossy(&buffer[..length as usize]));
    }
}

/// Delete *name* below *parent* and everything below it, by hand: each key is
/// first owned and locked to Administrators (so the account can no longer
/// change it), then opened as itself, refused if it is a link, emptied, and
/// deleted through that same handle. Nothing is looked up by name after the
/// check, so a link planted meanwhile cannot redirect the delete.
fn delete_tree_without_links(parent: HKEY, name: &[u16], label: &str) -> Result<(), String> {
    delete_tree_with(parent, name, label, unlock_for_delete)
}

/// [`delete_tree_without_links`] with the lock step given, so a test can run
/// it without elevation.
fn delete_tree_with(
    parent: HKEY,
    name: &[u16],
    label: &str,
    lock: fn(HKEY, &[u16]) -> Result<(), String>,
) -> Result<(), String> {
    lock(parent, name)?;
    const DELETE: u32 = 0x1_0000;
    let mut key: HKEY = null_mut();
    let opened = unsafe {
        RegOpenKeyExW(
            parent,
            name.as_ptr(),
            REG_OPTION_OPEN_LINK,
            KEY_ALL_ACCESS | DELETE,
            &mut key,
        )
    };
    if opened != 0 {
        return Err(format!(
            "native_sandbox_account_hive_key_failed:{opened}:{label}"
        ));
    }
    let key = Key(key);
    if is_link(key.0) {
        return Err(format!("native_sandbox_account_hive_link_refused:{label}"));
    }
    for child in subkeys(key.0, label)? {
        delete_tree_with(key.0, &wide(&child), &format!("{label}\\{child}"), lock)?;
    }
    if !subkeys(key.0, label)?.is_empty() {
        return Err(format!("native_sandbox_account_hive_key_raced:{label}"));
    }
    let status = unsafe { NtDeleteKey(key.0 as HANDLE) };
    if status != 0 {
        return Err(format!(
            "native_sandbox_account_hive_delete_failed:{status:#x}:{label}"
        ));
    }
    Ok(())
}

/// Delete whatever `ProtectedRoots` holds below *hive* and create it again,
/// empty, in the service's shape for *account*.
fn reset_protected_roots(hive: HKEY, account: &str) -> Result<String, String> {
    let store = open_path_without_links(hive, ROOT_STORE)?;
    let existing = wide(PROTECTED_ROOTS);
    let mut probe: HKEY = null_mut();
    let present = unsafe { RegOpenKeyExW(store.0, existing.as_ptr(), 0, READ_CONTROL, &mut probe) };
    if present == 0 {
        unsafe { RegCloseKey(probe) };
    }
    // Present, or present but unreadable even to Administrators: unlock it
    // through the restore privilege and delete it with everything below it.
    if present == 0 || present == 5 {
        delete_tree_without_links(store.0, &existing, PROTECTED_ROOTS)?;
    }
    let descriptor = Descriptor::from_sddl(&protected_roots_sddl(account))?;
    let attributes = SECURITY_ATTRIBUTES {
        nLength: size_of::<SECURITY_ATTRIBUTES>() as u32,
        lpSecurityDescriptor: descriptor.0,
        bInheritHandle: 0,
    };
    let mut created: HKEY = null_mut();
    let mut disposition = 0u32;
    let code = unsafe {
        RegCreateKeyExW(
            store.0,
            existing.as_ptr(),
            0,
            null(),
            REG_OPTION_NON_VOLATILE,
            KEY_ALL_ACCESS,
            &attributes,
            &mut created,
            &mut disposition,
        )
    };
    if code != 0 {
        return Err(format!("native_sandbox_account_hive_create_failed:{code}"));
    }
    unsafe { RegCloseKey(created) };
    // REG_CREATED_NEW_KEY: a key that appeared in between was not ours.
    if disposition != 1 {
        return Err("native_sandbox_account_hive_key_raced".into());
    }
    // Administrators are not on the new list, so the reset cannot read it
    // back; the profile scrub checks the shape as the account on every copy.
    Ok(protected_roots_sddl(account))
}

/// A short-lived process signed in as a pool account, so Windows loads the
/// account's hive under `HKEY_USERS\<sid>` the way any sign-in does. Ended on
/// drop; the profile service unloads the hive afterwards.
struct Session(HANDLE);

impl Session {
    fn start(index: usize) -> Result<Session, String> {
        let account = member_name(index);
        let password = credential(index)?;
        let system = system_drive()?.join("Windows").join("System32");
        let user = wide(&account);
        let domain = wide(".");
        let mut secret = wide(&password);
        // A command that only waits; nothing of the account's runs.
        let mut command = wide(&format!(
            "\"{}\" -n 120 127.0.0.1",
            system.join("PING.EXE").display()
        ));
        let directory = wide(&system.to_string_lossy());
        let mut startup: STARTUPINFOW = unsafe { std::mem::zeroed() };
        startup.cb = size_of::<STARTUPINFOW>() as u32;
        let mut information: PROCESS_INFORMATION = unsafe { std::mem::zeroed() };
        let created = unsafe {
            CreateProcessWithLogonW(
                user.as_ptr(),
                domain.as_ptr(),
                secret.as_ptr(),
                LOGON_WITH_PROFILE,
                null(),
                command.as_mut_ptr(),
                0x0800_0000, // CREATE_NO_WINDOW
                null(),
                directory.as_ptr(),
                &startup,
                &mut information,
            )
        };
        secret.iter_mut().for_each(|unit| *unit = 0);
        if created == 0 {
            let code = std::io::Error::last_os_error().raw_os_error().unwrap_or(0);
            return Err(format!(
                "native_sandbox_account_hive_session_failed:{code}:{account}"
            ));
        }
        unsafe { CloseHandle(information.hThread) };
        Ok(Session(information.hProcess))
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        unsafe {
            TerminateProcess(self.0, 1);
            WaitForSingleObject(self.0, 10_000);
            CloseHandle(self.0);
        }
    }
}

/// The account's hive, loaded under its SID, waiting up to ten seconds for a
/// sign-in that is still loading it.
fn loaded_hive(sid: &str) -> Option<HKEY> {
    let name = wide(sid);
    for _ in 0..100 {
        let mut hive: HKEY = null_mut();
        if unsafe { RegOpenKeyExW(HKEY_USERS, name.as_ptr(), 0, KEY_ALL_ACCESS, &mut hive) } == 0 {
            return Some(hive);
        }
        std::thread::sleep(std::time::Duration::from_millis(100));
    }
    None
}

/// Reset one pool account's `ProtectedRoots`, through its hive as a sign-in
/// loads it. A hive already loaded (the account is running) is used as it is.
fn reset_account(index: usize) -> Result<Value, String> {
    let name = member_name(index);
    let sid = account_sid(&name)?;
    let sid_text = sid_text(sid.as_ptr() as PSID)?;
    let already = loaded_hive_now(&sid_text);
    let session = if already {
        None
    } else {
        Some(Session::start(index)?)
    };
    let hive = loaded_hive(&sid_text)
        .ok_or_else(|| format!("native_sandbox_account_hive_not_loaded:{name}"))?;
    let result = reset_protected_roots(hive, &sid_text);
    unsafe { RegCloseKey(hive) };
    drop(session);
    let stored = result?;
    Ok(json!({
        "account": name,
        "reset": true,
        "descriptor": stored,
        "hive": if already { "loaded" } else { "signed_in" },
    }))
}

fn loaded_hive_now(sid: &str) -> bool {
    let name = wide(sid);
    let mut hive: HKEY = null_mut();
    let open = unsafe { RegOpenKeyExW(HKEY_USERS, name.as_ptr(), 0, KEY_ALL_ACCESS, &mut hive) };
    if open == 0 {
        unsafe { RegCloseKey(hive) };
    }
    open == 0
}

/// Reset `ProtectedRoots` for every pool account, record the result beside
/// the credentials, and fail if any account could not be reset.
pub fn reset_all() -> Result<Value, String> {
    enable_privileges(&[
        "SeBackupPrivilege",
        "SeRestorePrivilege",
        "SeTakeOwnershipPrivilege",
    ])?;
    let mut accounts = Vec::new();
    let mut failed = Vec::new();
    for index in 0..POOL_SIZE {
        match reset_account(index) {
            Ok(done) => accounts.push(done),
            Err(error) => failed.push(json!({ "account": member_name(index), "error": error })),
        }
    }
    let record = json!({
        "protected_roots_reset": failed.is_empty(),
        "accounts": accounts,
        "failed": failed,
    });
    if let Ok(path) = super::hive_reset_path() {
        let _ = fs::write(path, record.to_string());
    }
    if failed.is_empty() {
        Ok(record)
    } else {
        Err(format!(
            "native_sandbox_account_hive_reset_incomplete:{record}"
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_reset_key_takes_the_shape_the_profile_scrub_keeps() {
        let account = "S-1-5-21-1-2-3-1010";
        let sddl = protected_roots_sddl(account);
        assert!(sddl.starts_with(&format!("O:{account}D:P(")), "{sddl}");
        // Read for the account and certificate apps, full control for the
        // service alone: nothing else, and nothing the account may write.
        assert!(sddl.contains(&format!("(A;CI;KR;;;{account})")));
        assert!(sddl.contains(&format!(
            "(A;CI;KA;;;{})",
            super::super::isolation::CRYPTSVC_SID
        )));
        assert!(sddl.contains("(A;CI;KR;;;S-1-15-3-9)"));
        assert!(sddl.contains("(A;CI;KR;;;OW)"), "{sddl}");
        assert_eq!(sddl.matches("(A;").count(), 4);
        let allows = [
            "S-1-3-4".to_owned(),
            account.to_owned(),
            super::super::isolation::CRYPTSVC_SID.to_owned(),
            "S-1-15-3-9".to_owned(),
        ];
        assert!(
            super::super::isolation::ServiceHeldShape {
                owner: account,
                account,
                protected: true,
                allows: &allows,
            }
            .is_service_held()
        );
        assert!(super::super::isolation::service_held(&format!(
            "{ROOT_STORE}\\{PROTECTED_ROOTS}"
        )));
    }

    #[test]
    fn a_link_on_the_path_or_below_it_is_refused() {
        use windows_sys::Win32::System::Registry::{
            HKEY_CURRENT_USER, REG_OPTION_VOLATILE, RegDeleteKeyW, RegSetValueExW,
        };
        const REG_OPTION_CREATE_LINK: u32 = 0x2;
        let base = format!("Software\\RaikerLinkTest{}", std::process::id());
        let made = |path: &str, options: u32| {
            let name = wide(path);
            let mut key: HKEY = null_mut();
            let code = unsafe {
                RegCreateKeyExW(
                    HKEY_CURRENT_USER,
                    name.as_ptr(),
                    0,
                    null(),
                    options,
                    KEY_ALL_ACCESS,
                    null(),
                    &mut key,
                    null_mut(),
                )
            };
            assert_eq!(code, 0, "{path}");
            Key(key)
        };
        let target = format!("{base}\\Target");
        drop(made(&target, REG_OPTION_VOLATILE));
        let link = made(
            &format!("{base}\\Link"),
            REG_OPTION_VOLATILE | REG_OPTION_CREATE_LINK,
        );
        // A link names its target by its full native path.
        let sid = current_user_sid_text().unwrap();
        let destination: Vec<u16> = format!("\\Registry\\User\\{sid}\\{target}")
            .encode_utf16()
            .collect();
        let value = wide("SymbolicLinkValue");
        let set = unsafe {
            RegSetValueExW(
                link.0,
                value.as_ptr(),
                0,
                REG_LINK,
                destination.as_ptr().cast(),
                (destination.len() * 2) as u32,
            )
        };
        assert_eq!(set, 0);
        drop(link);
        let refused = open_path_without_links(HKEY_CURRENT_USER, &format!("{base}\\Link\\Inner"));
        assert_eq!(
            refused.err().as_deref(),
            Some("native_sandbox_account_hive_link_refused:Link")
        );
        let parent = open_path_without_links(HKEY_CURRENT_USER, &base).unwrap();
        assert_eq!(
            delete_tree_with(HKEY_CURRENT_USER, &wide(&base), "base", |_, _| Ok(()))
                .err()
                .as_deref(),
            Some("native_sandbox_account_hive_link_refused:base\\Link")
        );
        // The link is removed as itself, then the rest.
        let mut handle: HKEY = null_mut();
        let name = wide("Link");
        unsafe {
            RegOpenKeyExW(
                parent.0,
                name.as_ptr(),
                REG_OPTION_OPEN_LINK,
                KEY_ALL_ACCESS,
                &mut handle,
            );
            windows_sys::Win32::System::Registry::RegDeleteValueW(handle, value.as_ptr());
            RegCloseKey(handle);
            RegDeleteKeyW(parent.0, name.as_ptr());
        }
        drop(parent);
        unsafe {
            windows_sys::Win32::System::Registry::RegDeleteTreeW(
                HKEY_CURRENT_USER,
                wide(&base).as_ptr(),
            )
        };
    }

    #[test]
    fn a_created_key_reports_its_full_name_under_its_parent() {
        use windows_sys::Win32::System::Registry::{HKEY_CURRENT_USER, REG_OPTION_VOLATILE};
        let base = wide(&format!("Software\\RaikerNameTest{}", std::process::id()));
        let mut parent: HKEY = null_mut();
        let opened = unsafe {
            RegCreateKeyExW(
                HKEY_CURRENT_USER,
                base.as_ptr(),
                0,
                null(),
                REG_OPTION_VOLATILE,
                KEY_ALL_ACCESS,
                null(),
                &mut parent,
                null_mut(),
            )
        };
        assert_eq!(opened, 0);
        let parent = Key(parent);
        let name = key_name(parent.0).unwrap();
        assert!(name.starts_with("\\REGISTRY\\USER\\"), "{name}");
        assert!(
            name.ends_with(&format!("RaikerNameTest{}", std::process::id())),
            "{name}"
        );
        drop(parent);
        unsafe {
            windows_sys::Win32::System::Registry::RegDeleteTreeW(HKEY_CURRENT_USER, base.as_ptr())
        };
    }

    #[test]
    fn the_reset_descriptor_parses() {
        let descriptor = Descriptor::from_sddl(&protected_roots_sddl("S-1-5-21-1-2-3-1010"));
        assert!(descriptor.is_ok());
    }
}
