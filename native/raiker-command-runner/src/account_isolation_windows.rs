//! Task isolation for the restricted-account boundary (SB-1).
//!
//! Three things a standard account keeps between tasks unless Raiker takes
//! them away, and how each is taken away here:
//!
//! * **Its profile.** Files, tool configuration and per-user registry values
//!   a task writes under the account's profile would be read by the next task
//!   the account serves. Before an account starts serving a copy it did not
//!   serve already, the runner starts itself *as that account* with
//!   `--scrub-account-profile`, which empties the profile (everything but the
//!   loaded registry hives) and the per-user registry keys commands read.
//!   Deleting the profile itself needs elevation; scrubbing it as its own
//!   user does not.
//! * **Explicit entries inside a copy.** The account owns what it creates and
//!   may grant itself, or `Everyone`, explicit access on a descendant. Those
//!   outlive the root grant's revocation and, with traverse checking bypassed,
//!   stay reachable by path. When a copy's last run ends, every entry below the
//!   copy is given back to the owner and loses every allow entry except the
//!   owner's, SYSTEM's and Administrators'. A copy that cannot be scrubbed
//!   stays marked dirty and no account is granted anything until it is.
//! * **Explicit allows below a denied drive.** An explicit allow (for example
//!   `Authenticated Users` on a data folder) outranks the inherited deny setup
//!   places on other drives' roots. Setup scans each denied drive and adds an
//!   explicit deny for the sandbox group wherever a principal the account's
//!   token carries is explicitly allowed. Folders granted after setup are not
//!   seen until setup runs again; `status` reports when the scan last ran.

use super::*;
use std::os::windows::fs::MetadataExt;
use windows_sys::Win32::Foundation::INVALID_HANDLE_VALUE;
use windows_sys::Win32::Security::Authorization::{GetSecurityInfo, SetSecurityInfo};
use windows_sys::Win32::Security::{
    ACL_REVISION, AddAce, InitializeAcl, IsValidSid, OWNER_SECURITY_INFORMATION,
};
use windows_sys::Win32::Storage::FileSystem::{
    CreateFileW, FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT, FILE_SHARE_DELETE,
    FILE_SHARE_READ, FILE_SHARE_WRITE, OPEN_EXISTING, READ_CONTROL, WRITE_DAC, WRITE_OWNER,
};
use windows_sys::Win32::System::Registry::{
    HKEY, HKEY_CURRENT_USER, KEY_ALL_ACCESS, RegCloseKey, RegDeleteTreeW, RegEnumKeyExW,
    RegOpenKeyExW,
};

const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
const ACE_HEADER_SIZE: usize = 4;
const ERROR_FILE_NOT_FOUND: u32 = 2;
const ERROR_NO_MORE_ITEMS: u32 = 259;

/// SYSTEM and Administrators: the principals besides the owner that keep an
/// allow entry inside a scrubbed copy.
pub const KEPT_WELL_KNOWN: [&str; 2] = ["S-1-5-18", "S-1-5-32-544"];

/// Principals every sandbox account's token carries, besides its own SID and
/// the sandbox group: an explicit allow for any of them reaches the account.
pub const TOKEN_WELL_KNOWN: [&str; 8] = [
    "S-1-1-0",      // Everyone
    "S-1-2-0",      // Local
    "S-1-2-1",      // Console logon
    "S-1-5-4",      // Interactive
    "S-1-5-11",     // Authenticated Users
    "S-1-5-15",     // This Organization
    "S-1-5-32-545", // Users
    "S-1-5-113",    // Local account
];

/// Whether an allow entry for *sid* survives a copy scrub. Deny entries always
/// survive: they only ever take access away.
pub fn keeps_allow(sid: &str, owner: &str) -> bool {
    sid.eq_ignore_ascii_case(owner)
        || KEPT_WELL_KNOWN
            .iter()
            .any(|kept| kept.eq_ignore_ascii_case(sid))
}

/// Whether an explicit allow for *sid* below a denied drive reaches a sandbox
/// account whose own SIDs are *sandbox*.
pub fn reaches_account(sid: &str, sandbox: &[String]) -> bool {
    TOKEN_WELL_KNOWN
        .iter()
        .any(|known| known.eq_ignore_ascii_case(sid))
        || sandbox.iter().any(|own| own.eq_ignore_ascii_case(sid))
}

/// A file or folder opened for its security descriptor, never through a link.
struct Entry(HANDLE);

impl Entry {
    fn open(path: &Path, access: u32) -> Result<Entry, String> {
        let name = wide(&path.to_string_lossy());
        let handle = unsafe {
            CreateFileW(
                name.as_ptr(),
                access,
                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                null(),
                OPEN_EXISTING,
                FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
                null_mut(),
            )
        };
        if handle == INVALID_HANDLE_VALUE || handle.is_null() {
            return Err("native_sandbox_account_copy_unscrubbable".into());
        }
        Ok(Entry(handle))
    }
}

impl Drop for Entry {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.0) };
    }
}

/// One descriptor read from a handle, freed on drop.
struct Descriptor {
    raw: PSECURITY_DESCRIPTOR,
    owner: PSID,
    dacl: *mut ACL,
}

impl Descriptor {
    fn read(entry: &Entry) -> Result<Descriptor, String> {
        let mut owner: PSID = null_mut();
        let mut dacl: *mut ACL = null_mut();
        let mut raw: PSECURITY_DESCRIPTOR = null_mut();
        let read = unsafe {
            GetSecurityInfo(
                entry.0,
                SE_FILE_OBJECT,
                OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                &mut owner,
                null_mut(),
                &mut dacl,
                null_mut(),
                &mut raw,
            )
        };
        if read != 0 {
            return Err("native_sandbox_account_copy_unscrubbable".into());
        }
        Ok(Descriptor { raw, owner, dacl })
    }

    fn protected(&self) -> bool {
        let mut control: u16 = 0;
        let mut revision: u32 = 0;
        unsafe { GetSecurityDescriptorControl(self.raw, &mut control, &mut revision) };
        control & 0x1000 != 0 // SE_DACL_PROTECTED
    }
}

impl Drop for Descriptor {
    fn drop(&mut self) {
        unsafe { LocalFree(self.raw as HLOCAL) };
    }
}

/// `(type, flags, sid text, raw bytes)` for every entry of *acl*.
fn entries(acl: *mut ACL) -> Vec<(u8, u8, String, Vec<u8>)> {
    let mut out = Vec::new();
    if acl.is_null() {
        return out;
    }
    let count = unsafe { (*acl).AceCount };
    for index in 0..count {
        let mut ace: *mut c_void = null_mut();
        if unsafe { GetAce(acl, index as u32, &mut ace) } == 0 {
            continue;
        }
        let header = ace as *const ACCESS_ALLOWED_ACE;
        let kind = unsafe { (*header).Header.AceType };
        let flags = unsafe { (*header).Header.AceFlags };
        let size = unsafe { (*header).Header.AceSize } as usize;
        let bytes = unsafe { std::slice::from_raw_parts(ace as *const u8, size) }.to_vec();
        // Only the basic allow/deny types carry their SID at `SidStart`;
        // anything else (object, callback, audit) is kept as it is when it
        // denies and dropped when it may allow.
        let sid = if kind <= 1 {
            let start = unsafe { std::ptr::addr_of!((*header).SidStart) } as PSID;
            if unsafe { IsValidSid(start) } != 0 {
                sid_text(start).unwrap_or_default()
            } else {
                String::new()
            }
        } else {
            String::new()
        };
        out.push((kind, flags, sid, bytes));
    }
    out
}

/// Whether an entry is a deny type (`ACCESS_DENIED`, `..._OBJECT`, `..._CALLBACK`, `..._CALLBACK_OBJECT`).
fn is_deny(kind: u8) -> bool {
    matches!(kind, 1 | 6 | 10 | 12)
}

/// Build an ACL from raw entries, in their original order.
fn build_acl(kept: &[Vec<u8>]) -> Result<Vec<u8>, String> {
    let size = 8 + kept.iter().map(Vec::len).sum::<usize>();
    let mut buffer = vec![0u8; size.max(8 + ACE_HEADER_SIZE)];
    let acl = buffer.as_mut_ptr() as *mut ACL;
    if unsafe { InitializeAcl(acl, buffer.len() as u32, ACL_REVISION) } == 0 {
        return Err("native_sandbox_account_copy_unscrubbable".into());
    }
    for ace in kept {
        if unsafe {
            AddAce(
                acl,
                ACL_REVISION,
                u32::MAX,
                ace.as_ptr() as *const c_void,
                ace.len() as u32,
            )
        } == 0
        {
            return Err("native_sandbox_account_copy_unscrubbable".into());
        }
    }
    Ok(buffer)
}

/// Give one entry back to *owner* and drop every allow it carries for anyone
/// else but SYSTEM and Administrators. Returns whether anything changed.
fn scrub_entry(path: &Path, owner: &str, owner_sid: PSID) -> Result<bool, String> {
    let entry = Entry::open(path, READ_CONTROL | WRITE_DAC | WRITE_OWNER)?;
    let descriptor = Descriptor::read(&entry)?;
    let owned = !descriptor.owner.is_null()
        && sid_text(descriptor.owner)
            .map(|text| text.eq_ignore_ascii_case(owner))
            .unwrap_or(false);
    let all = entries(descriptor.dacl);
    let kept: Vec<Vec<u8>> = all
        .iter()
        .filter(|(kind, _, sid, _)| is_deny(*kind) || (*kind == 0 && keeps_allow(sid, owner)))
        .map(|(_, _, _, bytes)| bytes.clone())
        .collect();
    let dropped = kept.len() != all.len();
    if owned && !dropped {
        return Ok(false);
    }
    let mut acl = build_acl(&kept)?;
    let protection = if descriptor.protected() {
        PROTECTED_DACL
    } else {
        0
    };
    let written = unsafe {
        SetSecurityInfo(
            entry.0,
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION | protection,
            owner_sid,
            null_mut(),
            acl.as_mut_ptr() as *mut ACL,
            null(),
        )
    };
    if written != 0 {
        return Err("native_sandbox_account_copy_unscrubbable".into());
    }
    Ok(true)
}

/// Scrub every entry below *root* (not *root* itself, whose grant is revoked
/// separately). Links are scrubbed as links and never followed.
pub fn scrub_copy(root: &Path, owner: &str) -> Result<usize, String> {
    let owner_sid = sid_from_text(owner)?;
    let mut changed = 0;
    let mut pending = vec![root.to_path_buf()];
    while let Some(folder) = pending.pop() {
        let listing =
            fs::read_dir(&folder).map_err(|_| "native_sandbox_account_copy_unscrubbable")?;
        for item in listing {
            let item = item.map_err(|_| "native_sandbox_account_copy_unscrubbable")?;
            let path = item.path();
            let metadata = fs::symlink_metadata(&path)
                .map_err(|_| "native_sandbox_account_copy_unscrubbable")?;
            if scrub_entry(&path, owner, owner_sid.as_ptr() as PSID)? {
                changed += 1;
            }
            if metadata.is_dir() && metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT == 0 {
                pending.push(path);
            }
        }
    }
    Ok(changed)
}

fn sid_from_text(text: &str) -> Result<Vec<u8>, String> {
    let wide_text = wide(text);
    let mut sid: PSID = null_mut();
    if unsafe { ConvertStringSidToSidW(wide_text.as_ptr(), &mut sid) } == 0 {
        return Err("native_sandbox_account_sid_invalid".into());
    }
    let length = unsafe { windows_sys::Win32::Security::GetLengthSid(sid) } as usize;
    let bytes = unsafe { std::slice::from_raw_parts(sid as *const u8, length) }.to_vec();
    unsafe { LocalFree(sid as HLOCAL) };
    Ok(bytes)
}

/// Every folder or file below *drive* carrying an explicit allow that reaches
/// a sandbox account, without an explicit deny for the group already. Links
/// are never followed; entries Raiker cannot read are listed as unreadable.
pub fn explicit_allows(drive: &Path, sandbox: &[String], group: &str) -> (Vec<PathBuf>, usize) {
    let mut found = Vec::new();
    let mut unreadable = 0;
    let mut pending = vec![drive.to_path_buf()];
    while let Some(folder) = pending.pop() {
        let Ok(listing) = fs::read_dir(&folder) else {
            unreadable += 1;
            continue;
        };
        for item in listing.flatten() {
            let path = item.path();
            let Ok(metadata) = fs::symlink_metadata(&path) else {
                unreadable += 1;
                continue;
            };
            let Ok(entry) = Entry::open(&path, READ_CONTROL) else {
                unreadable += 1;
                continue;
            };
            let Ok(descriptor) = Descriptor::read(&entry) else {
                unreadable += 1;
                continue;
            };
            let all = entries(descriptor.dacl);
            let explicit = |(kind, flags, _, _): &&(u8, u8, String, Vec<u8>)| {
                *flags & (INHERITED_ACE as u8) == 0 && *kind <= 1
            };
            let allows = all
                .iter()
                .filter(explicit)
                .any(|(kind, _, sid, _)| *kind == 0 && reaches_account(sid, sandbox));
            let denied = all
                .iter()
                .filter(explicit)
                .any(|(kind, _, sid, _)| *kind == 1 && sid.eq_ignore_ascii_case(group));
            if allows && !denied {
                found.push(path.clone());
            }
            if metadata.is_dir() && metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT == 0 {
                pending.push(path);
            }
        }
    }
    (found, unreadable)
}

/// Add an explicit deny of everything for *group* on one entry, through a
/// handle opened on the entry itself (a link is denied as a link). Folders get
/// an inheritable deny; files a plain one. Returns the Windows error code.
pub fn deny_group(path: &Path, group: PSID) -> Result<(), u32> {
    let metadata =
        fs::symlink_metadata(path).map_err(|error| error.raw_os_error().unwrap_or(0) as u32)?;
    let entry = Entry::open(path, READ_CONTROL | WRITE_DAC)
        .map_err(|_| unsafe { windows_sys::Win32::Foundation::GetLastError() })?;
    let descriptor = Descriptor::read(&entry).map_err(|_| 0xffff_fff1u32)?;
    let mut access: EXPLICIT_ACCESS_W = unsafe { std::mem::zeroed() };
    access.grfAccessPermissions = GENERIC_ALL;
    access.grfAccessMode = DENY_ACCESS;
    access.grfInheritance = if metadata.is_dir() {
        CONTAINER_INHERIT_ACE | OBJECT_INHERIT_ACE
    } else {
        0
    };
    access.Trustee = TRUSTEE_W {
        pMultipleTrustee: null_mut(),
        MultipleTrusteeOperation: NO_MULTIPLE_TRUSTEE,
        TrusteeForm: TRUSTEE_IS_SID,
        TrusteeType: TRUSTEE_IS_UNKNOWN,
        ptstrName: group as *mut u16,
    };
    let mut updated: *mut ACL = null_mut();
    let merged = unsafe { SetEntriesInAclW(1, &access, descriptor.dacl, &mut updated) };
    if merged != 0 {
        return Err(merged);
    }
    let protection = if descriptor.protected() {
        PROTECTED_DACL
    } else {
        0
    };
    let written = unsafe {
        SetSecurityInfo(
            entry.0,
            SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION | protection,
            null_mut(),
            null_mut(),
            updated,
            null(),
        )
    };
    unsafe { LocalFree(updated as HLOCAL) };
    if written == 0 { Ok(()) } else { Err(written) }
}

/// Run as the sandbox account itself: empty its profile and the per-user
/// registry keys commands read, then recreate the folders a run expects.
pub fn scrub_own_profile() -> Result<Value, String> {
    let profile = std::env::var_os("USERPROFILE")
        .map(PathBuf::from)
        .ok_or("native_sandbox_account_profile_unknown")?;
    let account = std::env::var("USERNAME").unwrap_or_default();
    // Refuse to empty anything but a pool account's own profile folder.
    let named_for_pool =
        (0..POOL_SIZE).any(|index| member_name(index).eq_ignore_ascii_case(&account));
    let folder_matches = profile
        .file_name()
        .and_then(|name| name.to_str())
        .is_some_and(|name| {
            name.to_ascii_lowercase()
                .starts_with(&ACCOUNT.to_ascii_lowercase())
        });
    // A profile Windows could not load gets a temporary one (`C:\\Users\\TEMP`,
    // `TEMP.<domain>`), which it deletes at sign-off: nothing carries over.
    let temporary = profile
        .file_name()
        .and_then(|name| name.to_str())
        .is_some_and(|name| {
            let name = name.to_ascii_uppercase();
            name == "TEMP" || name.starts_with("TEMP.")
        });
    if named_for_pool && temporary {
        return Ok(json!({ "scrubbed": false, "temporary_profile": true }));
    }
    if !named_for_pool || !folder_matches {
        return Err(format!(
            "native_sandbox_account_profile_scrub_refused:{account}:{}",
            profile.display()
        ));
    }
    let mut kept = Vec::new();
    empty_folder(&profile, &mut kept)?;
    let keys = scrub_registry()?;
    for folder in [
        profile.join("AppData").join("Roaming"),
        profile.join("AppData").join("Local").join("Temp"),
    ] {
        fs::create_dir_all(&folder).map_err(|error| scrub_failure(&folder, &error))?;
    }
    Ok(json!({
        "scrubbed": true,
        "kept_entries": kept.len(),
        "registry_keys_cleared": keys,
    }))
}

/// The loaded registry hives: they cannot be deleted while the profile is in
/// use, and their keys are cleared through the registry instead.
pub fn is_hive(name: &str) -> bool {
    let lower = name.to_ascii_lowercase();
    lower.starts_with("ntuser.") || lower.starts_with("usrclass.dat")
}

fn empty_folder(folder: &Path, kept: &mut Vec<PathBuf>) -> Result<(), String> {
    let listing = fs::read_dir(folder).map_err(|error| scrub_failure(folder, &error))?;
    for item in listing.flatten() {
        let path = item.path();
        let name = item.file_name().to_string_lossy().into_owned();
        let Ok(metadata) = fs::symlink_metadata(&path) else {
            continue;
        };
        if metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            // A link (including the profile's legacy junctions): remove the
            // link itself, never what it points at.
            let removed = if metadata.is_dir() {
                fs::remove_dir(&path)
            } else {
                fs::remove_file(&path)
            };
            // Windows' legacy profile junctions ("Application Data" and the
            // like) belong to SYSTEM and refuse deletion; a link holds no
            // data of its own, so one that cannot go is kept and counted.
            if removed.is_err() {
                kept.push(path);
            }
            continue;
        }
        if metadata.is_dir() {
            empty_folder(&path, kept)?;
            if let Err(error) = fs::remove_dir(&path)
                && !holds_only_kept(&path, kept)
            {
                return Err(scrub_failure(&path, &error));
            }
        } else if let Err(error) = remove_file_clearing_read_only(&path) {
            if is_hive(&name) || outside_account_control(&path) {
                kept.push(path);
            } else {
                return Err(scrub_failure(&path, &error));
            }
        }
    }
    Ok(())
}

/// The refusal code with the entry that could not be removed, relative to
/// the profile, for the owner's diagnosis.
fn scrub_failure(path: &Path, error: &std::io::Error) -> String {
    format!(
        "native_sandbox_account_profile_scrub_failed:{}:{}",
        error.raw_os_error().unwrap_or(0),
        path.display()
    )
}

/// Remove a file, clearing the read-only attribute first if removal needs it.
fn remove_file_clearing_read_only(path: &Path) -> std::io::Result<()> {
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(error) => {
            let mut permissions = fs::metadata(path)?.permissions();
            if !permissions.readonly() {
                return Err(error);
            }
            #[allow(clippy::permissions_set_readonly_false)]
            permissions.set_readonly(false);
            fs::set_permissions(path, permissions)?;
            fs::remove_file(path)
        }
    }
}

/// Whether every entry left in *folder* is one the scrub chose to keep.
fn holds_only_kept(folder: &Path, kept: &[PathBuf]) -> bool {
    let Ok(listing) = fs::read_dir(folder) else {
        return false;
    };
    listing.flatten().all(|item| {
        let path = item.path();
        kept.contains(&path) || (path.is_dir() && holds_only_kept(&path, kept))
    })
}

/// A file Windows keeps in the profile that the account neither owns nor may
/// write (per-user caches owned by SYSTEM). A task cannot have planted or
/// changed one, so leaving it carries nothing between tasks. Anything the
/// account owns or can write and still cannot delete fails the scrub.
fn outside_account_control(path: &Path) -> bool {
    const FILE_WRITE_DATA: u32 = 0x0002;
    const FILE_APPEND_DATA: u32 = 0x0004;
    if Entry::open(path, FILE_WRITE_DATA).is_ok() || Entry::open(path, FILE_APPEND_DATA).is_ok() {
        return false;
    }
    let Ok(entry) = Entry::open(path, READ_CONTROL) else {
        // Not even its descriptor is readable: SYSTEM's, not the account's.
        return true;
    };
    let Ok(descriptor) = Descriptor::read(&entry) else {
        return true;
    };
    let owner = sid_text(descriptor.owner).unwrap_or_default();
    match current_user_sid_text() {
        Ok(own) => !owner.eq_ignore_ascii_case(&own),
        Err(_) => false,
    }
}

/// Per-user keys cleared before an account serves a new copy. `Software` loses
/// every vendor key; `Microsoft`'s own tree keeps only what Windows recreates
/// anyway, minus the keys that run code or change a command's environment.
pub const CLEARED_KEYS: [&str; 5] = [
    "Environment",
    "Software\\Classes",
    "Software\\Microsoft\\Command Processor",
    "Software\\Microsoft\\Windows\\CurrentVersion\\Run",
    "Software\\Microsoft\\Windows\\CurrentVersion\\RunOnce",
];
const KEPT_SOFTWARE: [&str; 3] = ["Microsoft", "Classes", "Policies"];

fn open_key(path: &str) -> Result<Option<HKEY>, String> {
    let name = wide(path);
    let mut key: HKEY = null_mut();
    let opened = unsafe {
        RegOpenKeyExW(
            HKEY_CURRENT_USER,
            name.as_ptr(),
            0,
            KEY_ALL_ACCESS,
            &mut key,
        )
    };
    match opened {
        0 => Ok(Some(key)),
        ERROR_FILE_NOT_FOUND => Ok(None),
        code => Err(format!(
            "native_sandbox_account_profile_scrub_failed:open:{code}:{path}"
        )),
    }
}

fn clear_key(path: &str) -> Result<bool, String> {
    let Some(key) = open_key(path)? else {
        return Ok(false);
    };
    let cleared = unsafe { RegDeleteTreeW(key, null()) };
    unsafe { RegCloseKey(key) };
    if cleared == 0 || cleared == ERROR_FILE_NOT_FOUND {
        Ok(true)
    } else {
        Err("native_sandbox_account_profile_scrub_failed:registry1".into())
    }
}

fn subkeys(key: HKEY) -> Result<Vec<String>, u32> {
    let mut names = Vec::new();
    let mut index = 0u32;
    loop {
        let mut buffer = [0u16; 256];
        let mut length = buffer.len() as u32;
        let read = unsafe {
            RegEnumKeyExW(
                key,
                index,
                buffer.as_mut_ptr(),
                &mut length,
                null(),
                null_mut(),
                null_mut(),
                null_mut(),
            )
        };
        if read == ERROR_NO_MORE_ITEMS {
            return Ok(names);
        }
        if read != 0 {
            return Err(read);
        }
        names.push(String::from_utf16_lossy(&buffer[..length as usize]));
        index += 1;
    }
}

/// Delete *name* below *parent* and everything in it. A key the account may
/// not write (one Windows or an installer made for it, owned by SYSTEM) is
/// left: a task cannot have planted or changed it. A key the account may
/// write and still cannot delete fails the scrub.
fn delete_key_tree(parent: HKEY, name: &str) -> Result<(), String> {
    const ERROR_ACCESS_DENIED: u32 = 5;
    const KEY_READ: u32 = 0x2_0019;
    const KEY_SET_VALUE: u32 = 0x0002;
    let sub = wide(name);
    if unsafe { RegDeleteTreeW(parent, sub.as_ptr()) } == 0 {
        return Ok(());
    }
    let mut key: HKEY = null_mut();
    let opened = unsafe { RegOpenKeyExW(parent, sub.as_ptr(), 0, KEY_READ, &mut key) };
    match opened {
        0 => {}
        ERROR_FILE_NOT_FOUND => return Ok(()),
        ERROR_ACCESS_DENIED => return Ok(()), // not even readable: not the account's
        code => {
            return Err(format!(
                "native_sandbox_account_profile_scrub_failed:key:{code}:{name}"
            ));
        }
    }
    let children = subkeys(key);
    let result = match children {
        Ok(children) => children
            .iter()
            .try_for_each(|child| delete_key_tree(key, child)),
        Err(code) => Err(format!(
            "native_sandbox_account_profile_scrub_failed:key:{code}:{name}"
        )),
    };
    unsafe { RegCloseKey(key) };
    result?;
    // Children are gone or kept; delete this key's own values and itself
    // where the account may, and keep it where it may not write it.
    if unsafe { RegDeleteTreeW(parent, sub.as_ptr()) } == 0 {
        return Ok(());
    }
    let mut writable: HKEY = null_mut();
    if unsafe { RegOpenKeyExW(parent, sub.as_ptr(), 0, KEY_SET_VALUE, &mut writable) } != 0 {
        return Ok(());
    }
    unsafe { RegCloseKey(writable) };
    let mut probe: HKEY = null_mut();
    if unsafe { RegOpenKeyExW(parent, sub.as_ptr(), 0, KEY_READ, &mut probe) } == 0 {
        let left = subkeys(probe).map(|left| left.is_empty()).unwrap_or(false);
        unsafe { RegCloseKey(probe) };
        if !left {
            // Only kept, unwritable children remain below a writable key.
            return Ok(());
        }
    }
    Err(format!(
        "native_sandbox_account_profile_scrub_failed:key:writable:{name}"
    ))
}

fn scrub_registry() -> Result<usize, String> {
    let mut cleared = 0;
    for path in CLEARED_KEYS {
        if clear_key(path)? {
            cleared += 1;
        }
    }
    // Vendor keys under Software: every subkey but the kept ones.
    if let Some(software) = open_key("Software")? {
        let names = match subkeys(software) {
            Ok(names) => names,
            Err(code) => {
                unsafe { RegCloseKey(software) };
                return Err(format!(
                    "native_sandbox_account_profile_scrub_failed:key:{code}:Software"
                ));
            }
        };
        for name in names {
            if KEPT_SOFTWARE
                .iter()
                .any(|kept| kept.eq_ignore_ascii_case(&name))
            {
                continue;
            }
            match delete_key_tree(software, &name) {
                Ok(()) => cleared += 1,
                Err(error) => {
                    unsafe { RegCloseKey(software) };
                    return Err(error);
                }
            }
        }
        unsafe { RegCloseKey(software) };
    }
    Ok(cleared)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_scrubbed_copy_keeps_allows_only_for_the_owner_system_and_administrators() {
        let owner = "S-1-5-21-1-2-3-1001";
        assert!(keeps_allow(owner, owner));
        assert!(keeps_allow("S-1-5-18", owner));
        assert!(keeps_allow("S-1-5-32-544", owner));
        for dropped in [
            "S-1-1-0",
            "S-1-5-11",
            "S-1-5-32-545",
            "S-1-3-0",
            "S-1-5-21-1-2-3-1010",
        ] {
            assert!(!keeps_allow(dropped, owner), "{dropped}");
        }
    }

    #[test]
    fn every_principal_the_account_token_carries_counts_below_a_denied_drive() {
        let sandbox = vec![
            "S-1-5-21-9-9-9-1010".to_owned(),
            "S-1-5-21-9-9-9-1020".to_owned(),
        ];
        for reaching in [
            "S-1-1-0",
            "s-1-5-11",
            "S-1-5-32-545",
            "S-1-5-21-9-9-9-1010",
            "S-1-5-21-9-9-9-1020",
        ] {
            assert!(reaches_account(reaching, &sandbox), "{reaching}");
        }
        for other in ["S-1-5-18", "S-1-5-32-544", "S-1-5-21-1-2-3-1001"] {
            assert!(!reaches_account(other, &sandbox), "{other}");
        }
    }

    #[test]
    fn only_loaded_hives_survive_a_profile_scrub() {
        for hive in [
            "NTUSER.DAT",
            "ntuser.dat.LOG1",
            "NTUSER.DAT{guid}.TM.blf",
            "UsrClass.dat",
            "UsrClass.dat.LOG2",
        ] {
            assert!(is_hive(hive), "{hive}");
        }
        for other in [".gitconfig", "ntuser.ini.bak2", ".npmrc", "settings.json"] {
            assert_eq!(is_hive(other), other.starts_with("ntuser."), "{other}");
        }
    }

    #[test]
    fn the_registry_scrub_clears_the_keys_that_run_code_or_change_the_environment() {
        for key in [
            "Environment",
            "Software\\Microsoft\\Command Processor",
            "Software\\Classes",
        ] {
            assert!(CLEARED_KEYS.contains(&key), "{key}");
        }
    }

    #[test]
    fn the_drive_scan_finds_an_explicit_allow_and_skips_one_already_denied() {
        let root = std::env::temp_dir().join(format!("raiker-scan-{}", std::process::id()));
        let open = root.join("shared");
        let closed = root.join("closed");
        fs::create_dir_all(&open).unwrap();
        fs::create_dir_all(&closed).unwrap();
        let icacls = |path: &Path, args: &[&str]| {
            assert!(
                std::process::Command::new("icacls")
                    .arg(path)
                    .args(args)
                    .output()
                    .unwrap()
                    .status
                    .success()
            );
        };
        // Authenticated Users, the explicit allow a data drive typically carries.
        icacls(&open, &["/grant", "*S-1-5-11:(OI)(CI)(R)"]);
        icacls(&closed, &["/grant", "*S-1-5-11:(OI)(CI)(R)"]);
        // Guests stands in for the sandbox group, already denied on *closed*.
        icacls(&closed, &["/deny", "*S-1-5-32-546:(OI)(CI)(F)"]);
        let (found, _) = explicit_allows(&root, &[], "S-1-5-32-546");
        let _ = fs::remove_dir_all(&root);
        assert!(found.contains(&open), "{found:?}");
        assert!(!found.contains(&closed), "{found:?}");
    }

    #[test]
    fn a_rebuilt_acl_keeps_entries_in_their_order() {
        let mut deny = vec![1u8, 0, 20, 0];
        deny.extend_from_slice(&[0xff, 0x01, 0x1f, 0x00]);
        deny.extend_from_slice(&[1, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0]); // S-1-1-0
        let mut allow = deny.clone();
        allow[0] = 0;
        let acl = build_acl(&[deny.clone(), allow.clone()]).unwrap();
        let listed = entries(acl.as_ptr() as *mut ACL);
        assert_eq!(listed.len(), 2);
        assert_eq!(listed[0].0, 1);
        assert_eq!(listed[1].0, 0);
        assert_eq!(listed[0].2, "S-1-1-0");
    }
}
