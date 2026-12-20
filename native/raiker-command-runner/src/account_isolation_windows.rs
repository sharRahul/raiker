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
use windows_sys::Win32::Security::Authorization::{
    GetSecurityInfo, SE_REGISTRY_KEY, SetSecurityInfo,
};
use windows_sys::Win32::Security::{
    ACL_REVISION, AddAce, InitializeAcl, IsValidSid, OWNER_SECURITY_INFORMATION,
};
use windows_sys::Win32::Storage::FileSystem::{
    BY_HANDLE_FILE_INFORMATION, CreateFileW, DELETE, FILE_FLAG_BACKUP_SEMANTICS,
    FILE_FLAG_OPEN_REPARSE_POINT, FILE_LIST_DIRECTORY, FILE_SHARE_DELETE, FILE_SHARE_READ,
    FILE_SHARE_WRITE, FileFullDirectoryInfo, FileFullDirectoryRestartInfo,
    GetFileInformationByHandle, GetFileInformationByHandleEx, GetFinalPathNameByHandleW,
    OPEN_EXISTING, READ_CONTROL, WRITE_DAC, WRITE_OWNER,
};
use windows_sys::Win32::System::Registry::{
    HKEY, HKEY_CURRENT_USER, KEY_CREATE_SUB_KEY, KEY_QUERY_VALUE, KEY_SET_VALUE, RegCloseKey,
    RegDeleteTreeW, RegDeleteValueW, RegEnumKeyExW, RegEnumValueW, RegOpenKeyExW,
    RegSetKeySecurity,
};

const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
const ACE_HEADER_SIZE: usize = 4;
const ERROR_FILE_NOT_FOUND: u32 = 2;
const ERROR_NO_MORE_ITEMS: u32 = 259;
const ERROR_ACCESS_DENIED: u32 = 5;
const ERROR_NO_MORE_FILES: u32 = 18;

/// SYSTEM, Administrators and TrustedInstaller: the only owners whose entries a
/// profile scrub may leave in place, and only when the account cannot write
/// them. An entry whose owner cannot be read is never left.
pub const TRUSTED_OWNERS: [&str; 3] = [
    "S-1-5-18",
    "S-1-5-32-544",
    "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464",
];

/// Whether *sid* is an owner Windows, not the account, put there.
pub fn trusted_owner(sid: &str) -> bool {
    TRUSTED_OWNERS
        .iter()
        .any(|owner| owner.eq_ignore_ascii_case(sid))
}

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

impl Entry {
    /// Open *path* and confirm the handle is that entry: no link anywhere on
    /// the way redirected it. A folder swapped for a junction after it was
    /// listed resolves elsewhere and is refused.
    fn open_exact(path: &Path, access: u32) -> Result<Entry, String> {
        let entry = Entry::open(path, access)?;
        if !same_path(path, &entry.final_path()?) {
            return Err("native_sandbox_account_copy_moved".into());
        }
        Ok(entry)
    }

    /// How many names (hard links) the entry this handle holds has.
    fn links(&self) -> Result<u32, String> {
        let mut information: BY_HANDLE_FILE_INFORMATION = unsafe { std::mem::zeroed() };
        if unsafe { GetFileInformationByHandle(self.0, &mut information) } == 0 {
            return Err("native_sandbox_account_copy_unscrubbable".into());
        }
        Ok(information.nNumberOfLinks)
    }

    fn final_path(&self) -> Result<String, String> {
        let mut buffer = vec![0u16; 1024];
        loop {
            let length = unsafe {
                GetFinalPathNameByHandleW(self.0, buffer.as_mut_ptr(), buffer.len() as u32, 0)
            } as usize;
            if length == 0 {
                return Err("native_sandbox_account_copy_unscrubbable".into());
            }
            if length < buffer.len() {
                return Ok(String::from_utf16_lossy(&buffer[..length]));
            }
            buffer.resize(length + 1, 0);
        }
    }

    /// `(name, attributes)` of every entry in the folder this handle holds,
    /// read through the handle itself.
    fn list(&self) -> Result<Vec<(String, u32)>, String> {
        let mut out = Vec::new();
        let mut buffer = vec![0u64; 8192];
        let mut class = FileFullDirectoryRestartInfo;
        loop {
            let read = unsafe {
                GetFileInformationByHandleEx(
                    self.0,
                    class,
                    buffer.as_mut_ptr() as *mut c_void,
                    (buffer.len() * 8) as u32,
                )
            };
            if read == 0 {
                let code = unsafe { windows_sys::Win32::Foundation::GetLastError() };
                if code == ERROR_NO_MORE_FILES {
                    return Ok(out);
                }
                return Err("native_sandbox_account_copy_unscrubbable".into());
            }
            class = FileFullDirectoryInfo;
            let bytes = unsafe {
                std::slice::from_raw_parts(buffer.as_ptr() as *const u8, buffer.len() * 8)
            };
            let mut offset = 0usize;
            loop {
                let field = |at: usize| {
                    u32::from_le_bytes(bytes[offset + at..offset + at + 4].try_into().unwrap())
                };
                let next = field(0) as usize;
                let attributes = field(56);
                let length = field(60) as usize;
                let name: Vec<u16> = bytes[offset + 68..offset + 68 + length]
                    .as_chunks::<2>()
                    .0
                    .iter()
                    .map(|pair| u16::from_le_bytes(*pair))
                    .collect();
                let name = String::from_utf16_lossy(&name);
                if name != "." && name != ".." {
                    out.push((name, attributes));
                }
                if next == 0 {
                    break;
                }
                offset += next;
            }
        }
    }
}

/// Whether *final* (as `GetFinalPathNameByHandleW` reports it) names *path*.
pub fn same_path(path: &Path, final_path: &str) -> bool {
    fn plain(text: &str) -> String {
        let text = text
            .strip_prefix("\\\\?\\UNC\\")
            .map(|rest| format!("\\\\{rest}"))
            .unwrap_or_else(|| text.strip_prefix("\\\\?\\").unwrap_or(text).to_owned());
        text.trim_end_matches('\\').to_ascii_lowercase()
    }
    plain(&path.to_string_lossy()) == plain(final_path)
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
    let entry = Entry::open_exact(path, READ_CONTROL | WRITE_DAC | WRITE_OWNER)?;
    // A file's descriptor is shared by all its names. A second hard link may
    // be a file outside the copy the account could reach: never re-own it.
    if entry.links()? > 1 {
        return Err("native_sandbox_account_copy_hard_link".into());
    }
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
        // Listed through a handle that is the folder itself: never a link,
        // never a folder a junction swapped in after its parent was read.
        let handle = Entry::open_exact(&folder, FILE_LIST_DIRECTORY)?;
        for (name, attributes) in handle.list()? {
            let path = folder.join(&name);
            if scrub_entry(&path, owner, owner_sid.as_ptr() as PSID)? {
                changed += 1;
            }
            const FILE_ATTRIBUTE_DIRECTORY: u32 = 0x10;
            if attributes & FILE_ATTRIBUTE_DIRECTORY != 0
                && attributes & FILE_ATTRIBUTE_REPARSE_POINT == 0
            {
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
    empty_folder(&profile, &profile, &mut kept)?;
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

fn empty_folder(profile: &Path, folder: &Path, kept: &mut Vec<PathBuf>) -> Result<(), String> {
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
            match removed {
                Ok(()) => {}
                Err(_) if legacy_profile_link(&path, profile) => kept.push(path),
                Err(error) => return Err(scrub_failure(&path, &error)),
            }
            continue;
        }
        if metadata.is_dir() {
            empty_folder(profile, &path, kept)?;
            if let Err(error) = fs::remove_dir(&path)
                && !holds_only_kept(&path, kept)
            {
                return Err(scrub_failure(&path, &error));
            }
        } else if let Err(error) = remove_file_clearing_read_only(&path) {
            if is_hive(&name) || kept_by_windows(&path) {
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

/// One of Windows' legacy profile junctions (`Application Data`, `Local
/// Settings`, ...): owned by SYSTEM, Administrators or TrustedInstaller, and a
/// mount point whose target is inside the account's own profile, which the
/// scrub empties anyway. Windows lets the account change these, so one that a
/// task pointed anywhere else is not kept: it fails the scrub.
fn legacy_profile_link(path: &Path, profile: &Path) -> bool {
    const FILE_READ_ATTRIBUTES: u32 = 0x80;
    let Ok(entry) = Entry::open(path, READ_CONTROL | FILE_READ_ATTRIBUTES) else {
        return false;
    };
    let Ok(descriptor) = Descriptor::read(&entry) else {
        return false;
    };
    let trusted = !descriptor.owner.is_null()
        && sid_text(descriptor.owner)
            .map(|owner| trusted_owner(&owner))
            .unwrap_or(false);
    trusted && mount_point_target(&entry).is_some_and(|target| inside(Path::new(&target), profile))
}

/// The substitute name of a mount point (junction), without its `\??\`.
fn mount_point_target(entry: &Entry) -> Option<String> {
    const FSCTL_GET_REPARSE_POINT: u32 = 0x0009_00A8;
    const IO_REPARSE_TAG_MOUNT_POINT: u32 = 0xA000_0003;
    let mut buffer = vec![0u8; 16 * 1024];
    let mut returned = 0u32;
    let read = unsafe {
        windows_sys::Win32::System::IO::DeviceIoControl(
            entry.0,
            FSCTL_GET_REPARSE_POINT,
            null(),
            0,
            buffer.as_mut_ptr() as *mut c_void,
            buffer.len() as u32,
            &mut returned,
            null_mut(),
        )
    };
    if read == 0 || (returned as usize) < 16 {
        return None;
    }
    let field = |at: usize| u16::from_le_bytes([buffer[at], buffer[at + 1]]) as usize;
    if u32::from_le_bytes(buffer[0..4].try_into().ok()?) != IO_REPARSE_TAG_MOUNT_POINT {
        return None;
    }
    let (offset, length) = (field(8), field(10));
    let start = 16 + offset;
    let units: Vec<u16> = buffer
        .get(start..start + length)?
        .as_chunks::<2>()
        .0
        .iter()
        .map(|pair| u16::from_le_bytes(*pair))
        .collect();
    let target = String::from_utf16_lossy(&units);
    Some(target.strip_prefix("\\??\\").unwrap_or(&target).to_owned())
}

/// Whether *path* is *root* or below it, compared without case.
pub fn inside(path: &Path, root: &Path) -> bool {
    let path = path
        .to_string_lossy()
        .trim_end_matches('\\')
        .to_ascii_lowercase();
    let root = root
        .to_string_lossy()
        .trim_end_matches('\\')
        .to_ascii_lowercase();
    path == root || path.starts_with(&format!("{root}\\"))
}

/// An entry Windows keeps in the profile: owned by SYSTEM, Administrators or
/// TrustedInstaller, and one the account may neither write, delete nor
/// re-permission. A task cannot have planted or changed one, so leaving it
/// carries nothing between tasks. An entry whose owner cannot be read, or that
/// the account could change, fails the scrub instead.
fn kept_by_windows(path: &Path) -> bool {
    const FILE_WRITE_DATA: u32 = 0x0002;
    const FILE_APPEND_DATA: u32 = 0x0004;
    for access in [
        FILE_WRITE_DATA,
        FILE_APPEND_DATA,
        DELETE,
        WRITE_DAC,
        WRITE_OWNER,
    ] {
        if Entry::open(path, access).is_ok() {
            return false;
        }
    }
    let Ok(entry) = Entry::open(path, READ_CONTROL) else {
        return false;
    };
    let Ok(descriptor) = Descriptor::read(&entry) else {
        return false;
    };
    !descriptor.owner.is_null()
        && sid_text(descriptor.owner)
            .map(|owner| trusted_owner(&owner))
            .unwrap_or(false)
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

/// A key Windows made for the account: owned by SYSTEM, Administrators or
/// TrustedInstaller, and one the account may neither set values in nor add
/// keys below. Its owner must be readable; otherwise it is not kept.
fn key_kept_by_windows(parent: HKEY, name: &[u16], path: &str) -> bool {
    key_not_kept(parent, name, path).is_none()
}

/// Keys a Windows service creates under the account's own name and then locks
/// against it (its owner is the account, but an `OWNER RIGHTS` entry takes the
/// owner's implicit rights away). `ProtectedRoots` is written only by the
/// Cryptographic Services service. Kept only after every write probe failed;
/// the root certificates themselves (`...\Root\Certificates`) are deleted.
pub const SERVICE_HELD_KEYS: [&str; 1] =
    ["Software\\Microsoft\\SystemCertificates\\Root\\ProtectedRoots"];

/// The owner of *name* below *parent*, as a SID string.
fn key_owner(parent: HKEY, name: &[u16]) -> Option<String> {
    let mut key: HKEY = null_mut();
    if unsafe { RegOpenKeyExW(parent, name.as_ptr(), 0, READ_CONTROL, &mut key) } != 0 {
        return None;
    }
    let mut owner: PSID = null_mut();
    let mut raw: PSECURITY_DESCRIPTOR = null_mut();
    let read = unsafe {
        GetSecurityInfo(
            key as HANDLE,
            SE_REGISTRY_KEY,
            OWNER_SECURITY_INFORMATION,
            &mut owner,
            null_mut(),
            null_mut(),
            null_mut(),
            &mut raw,
        )
    };
    unsafe { RegCloseKey(key) };
    let text = (read == 0 && !owner.is_null())
        .then(|| sid_text(owner).ok())
        .flatten();
    if !raw.is_null() {
        unsafe { LocalFree(raw as HLOCAL) };
    }
    text
}

/// Give the account full control over *name* below *parent*, through the
/// WRITE_DAC that owning it grants, when the account owns it and may neither
/// write nor delete it otherwise. Whether that was done.
fn take_for_delete(parent: HKEY, name: &[u16]) -> bool {
    let Ok(account) = current_user_sid_text() else {
        return false;
    };
    if key_owner(parent, name).as_deref() != Some(account.as_str()) {
        return false;
    }
    for access in [KEY_SET_VALUE, KEY_CREATE_SUB_KEY, DELETE] {
        let mut probe: HKEY = null_mut();
        if unsafe { RegOpenKeyExW(parent, name.as_ptr(), 0, access, &mut probe) } == 0 {
            // Writable already: what stops the delete is a kept key below.
            unsafe { RegCloseKey(probe) };
            return false;
        }
    }
    use windows_sys::Win32::Security::Authorization::{
        ConvertStringSecurityDescriptorToSecurityDescriptorW, SDDL_REVISION_1,
    };
    let mut key: HKEY = null_mut();
    if unsafe { RegOpenKeyExW(parent, name.as_ptr(), 0, WRITE_DAC, &mut key) } != 0 {
        return false;
    }
    let sddl = wide(&format!("D:P(A;CI;KA;;;{account})"));
    let mut descriptor: PSECURITY_DESCRIPTOR = null_mut();
    let parsed = unsafe {
        ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl.as_ptr(),
            SDDL_REVISION_1,
            &mut descriptor,
            null_mut(),
        )
    };
    let written = parsed != 0
        && unsafe { RegSetKeySecurity(key, DACL_SECURITY_INFORMATION, descriptor) } == 0;
    unsafe {
        if !descriptor.is_null() {
            windows_sys::Win32::Foundation::LocalFree(descriptor as _);
        }
        RegCloseKey(key);
    }
    written
}

pub fn service_held(path: &str) -> bool {
    SERVICE_HELD_KEYS
        .iter()
        .any(|held| held.eq_ignore_ascii_case(path))
}

/// Why a key is not one Windows keeps for the account, or `None` if it is.
fn key_not_kept(parent: HKEY, name: &[u16], path: &str) -> Option<String> {
    for access in [
        KEY_SET_VALUE,
        KEY_CREATE_SUB_KEY,
        WRITE_DAC,
        WRITE_OWNER,
        DELETE,
    ] {
        let mut probe: HKEY = null_mut();
        if unsafe { RegOpenKeyExW(parent, name.as_ptr(), 0, access, &mut probe) } == 0 {
            unsafe { RegCloseKey(probe) };
            return Some(format!("writable{access:#x}"));
        }
    }
    let mut key: HKEY = null_mut();
    let opened = unsafe { RegOpenKeyExW(parent, name.as_ptr(), 0, READ_CONTROL, &mut key) };
    if opened != 0 {
        return Some(format!("unreadable{opened}"));
    }
    let mut owner: PSID = null_mut();
    let mut dacl: *mut ACL = null_mut();
    let mut raw: PSECURITY_DESCRIPTOR = null_mut();
    let read = unsafe {
        GetSecurityInfo(
            key as HANDLE,
            SE_REGISTRY_KEY,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
            &mut owner,
            null_mut(),
            &mut dacl,
            null_mut(),
            &mut raw,
        )
    };
    unsafe { RegCloseKey(key) };
    if read != 0 || owner.is_null() || raw.is_null() {
        if !raw.is_null() {
            unsafe { LocalFree(raw as HLOCAL) };
        }
        return Some(format!("owner-unreadable{read}"));
    }
    let owner_text = sid_text(owner).unwrap_or_default();
    let mut control: u16 = 0;
    let mut revision: u32 = 0;
    unsafe { GetSecurityDescriptorControl(raw, &mut control, &mut revision) };
    let allows: Vec<String> = entries(dacl)
        .into_iter()
        .filter(|(kind, ..)| !is_deny(*kind))
        .map(|(_, _, sid, _)| sid)
        .collect();
    unsafe { LocalFree(raw as HLOCAL) };
    if trusted_owner(&owner_text) {
        return None;
    }
    let account = current_user_sid_text().unwrap_or_default();
    let shape = ServiceHeldShape {
        owner: &owner_text,
        account: &account,
        protected: control & 0x1000 != 0,
        allows: &allows,
    };
    if service_held(path) && shape.is_service_held() {
        None
    } else {
        Some(format!("owner:{owner_text}"))
    }
}

/// What a service-held key must look like: owned by the account (the service
/// created it while impersonating the account), its access list protected,
/// granting the service, and allowing no one but the account, the service,
/// `OWNER RIGHTS` and app packages. The write probes must already have failed.
pub struct ServiceHeldShape<'a> {
    pub owner: &'a str,
    pub account: &'a str,
    pub protected: bool,
    pub allows: &'a [String],
}

/// The Cryptographic Services service SID, the only writer of `ProtectedRoots`.
pub const CRYPTSVC_SID: &str = "S-1-5-80-242729624-280608522-2219052887-3187409060-2225943459";

impl ServiceHeldShape<'_> {
    pub fn is_service_held(&self) -> bool {
        let allowed = |sid: &str| {
            sid.eq_ignore_ascii_case(self.account)
                || sid.eq_ignore_ascii_case(CRYPTSVC_SID)
                || sid.eq_ignore_ascii_case("S-1-3-4")
                || sid.to_ascii_uppercase().starts_with("S-1-15-")
        };
        !self.account.is_empty()
            && self.owner.eq_ignore_ascii_case(self.account)
            && self.protected
            && self
                .allows
                .iter()
                .any(|sid| sid.eq_ignore_ascii_case(CRYPTSVC_SID))
            && self.allows.iter().all(|sid| allowed(sid))
    }
}

/// Delete every value of *key* (opened for query and set).
fn clear_values(key: HKEY, name: &str) -> Result<(), String> {
    loop {
        let mut buffer = [0u16; 16_384];
        let mut length = buffer.len() as u32;
        let read = unsafe {
            RegEnumValueW(
                key,
                0,
                buffer.as_mut_ptr(),
                &mut length,
                null(),
                null_mut(),
                null_mut(),
                null_mut(),
            )
        };
        if read == ERROR_NO_MORE_ITEMS {
            return Ok(());
        }
        if read != 0 {
            return Err(format!(
                "native_sandbox_account_profile_scrub_failed:values:{read}:{name}"
            ));
        }
        let mut value = buffer[..length as usize].to_vec();
        value.push(0);
        let deleted = unsafe { RegDeleteValueW(key, value.as_ptr()) };
        if deleted != 0 {
            return Err(format!(
                "native_sandbox_account_profile_scrub_failed:value:{deleted}:{name}"
            ));
        }
    }
}

/// Delete *name* below *parent* and everything in it. Only a key Windows made
/// for the account and the account cannot change (`key_kept_by_windows`) is
/// left; a writable key that holds kept keys loses all its values and every
/// other child. Anything else that cannot go fails the scrub.
/// *path* is *name*'s full path below `HKEY_CURRENT_USER`.
fn delete_key_tree(parent: HKEY, name: &str, path: &str) -> Result<(), String> {
    const KEY_READ: u32 = 0x2_0019;
    let sub = wide(name);
    if unsafe { RegDeleteTreeW(parent, sub.as_ptr()) } == 0 {
        return Ok(());
    }
    // A key the account owns but may only read (say, one a service created
    // under a key it locked) is still the account's to change: owning it
    // grants WRITE_DAC. Use that to give the owner full control, and delete
    // it, so it cannot carry anything from one task to the next. The keys a
    // service holds on purpose are left to the kept-key check below.
    if !service_held(path)
        && take_for_delete(parent, &sub)
        && unsafe { RegDeleteTreeW(parent, sub.as_ptr()) } == 0
    {
        return Ok(());
    }
    let mut key: HKEY = null_mut();
    let opened = unsafe { RegOpenKeyExW(parent, sub.as_ptr(), 0, KEY_READ, &mut key) };
    match opened {
        0 => {}
        ERROR_FILE_NOT_FOUND => return Ok(()),
        ERROR_ACCESS_DENIED if key_kept_by_windows(parent, &sub, path) => return Ok(()),
        code => {
            return Err(format!(
                "native_sandbox_account_profile_scrub_failed:key:{code}:{name}"
            ));
        }
    }
    let result = match subkeys(key) {
        Ok(children) => children
            .iter()
            .try_for_each(|child| delete_key_tree(key, child, &format!("{path}\\{child}"))),
        Err(code) => Err(format!(
            "native_sandbox_account_profile_scrub_failed:key:{code}:{name}"
        )),
    };
    unsafe { RegCloseKey(key) };
    result?;
    if unsafe { RegDeleteTreeW(parent, sub.as_ptr()) } == 0 {
        return Ok(());
    }
    if key_kept_by_windows(parent, &sub, path) {
        return Ok(());
    }
    // Writable, and only kept keys left below it: it may carry no values.
    let mut writable: HKEY = null_mut();
    if unsafe {
        RegOpenKeyExW(
            parent,
            sub.as_ptr(),
            0,
            KEY_QUERY_VALUE | KEY_SET_VALUE,
            &mut writable,
        )
    } != 0
    {
        return Err(format!(
            "native_sandbox_account_profile_scrub_failed:key:kept:{}:{name}",
            key_not_kept(parent, &sub, path).unwrap_or_default()
        ));
    }
    let cleared = clear_values(writable, name);
    unsafe { RegCloseKey(writable) };
    cleared
}

/// Empty `HKEY_CURRENT_USER`: every top-level key (including `Volatile
/// Environment`, which Windows writes again at the next sign-in) and every
/// value of the root itself. Only keys Windows keeps for the account survive. Returns how many top-level keys went.
fn scrub_registry() -> Result<usize, String> {
    let names = subkeys(HKEY_CURRENT_USER).map_err(|code| {
        format!("native_sandbox_account_profile_scrub_failed:key:{code}:HKEY_CURRENT_USER")
    })?;
    let mut cleared = 0;
    for name in names {
        delete_key_tree(HKEY_CURRENT_USER, &name, &name)?;
        cleared += 1;
    }
    clear_values(HKEY_CURRENT_USER, "HKEY_CURRENT_USER")?;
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
    fn the_service_held_key_is_kept_only_at_its_path_and_in_its_service_shape() {
        assert!(service_held(
            "Software\\Microsoft\\SystemCertificates\\Root\\ProtectedRoots"
        ));
        assert!(!service_held("Software\\Planted\\ProtectedRoots"));
        assert!(!service_held("ProtectedRoots"));
        let account = "S-1-5-21-1-2-3-1010";
        let allows = |sids: &[&str]| sids.iter().map(|s| (*s).to_owned()).collect::<Vec<_>>();
        let real = allows(&[account, CRYPTSVC_SID, "S-1-15-3-9"]);
        let shape = |owner, protected, allows: &[String]| {
            ServiceHeldShape {
                owner,
                account,
                protected,
                allows,
            }
            .is_service_held()
        };
        assert!(shape(account, true, &real));
        // Not the account's, not protected, no service, or someone else allowed.
        assert!(!shape("S-1-5-21-9-9-9-500", true, &real));
        assert!(!shape(account, false, &real));
        assert!(!shape(account, true, &allows(&[account, "S-1-15-3-9"])));
        assert!(!shape(
            account,
            true,
            &allows(&[account, CRYPTSVC_SID, "S-1-1-0"])
        ));
        assert!(
            !ServiceHeldShape {
                owner: account,
                account: "",
                protected: true,
                allows: &real
            }
            .is_service_held()
        );
    }

    #[test]
    fn only_windows_owners_may_keep_an_entry_the_account_cannot_remove() {
        for owner in TRUSTED_OWNERS {
            assert!(trusted_owner(owner), "{owner}");
        }
        // The account itself, its group, Users, Everyone: never kept.
        for other in [
            "S-1-5-21-1-2-3-1001",
            "S-1-5-32-545",
            "S-1-1-0",
            "S-1-5-11",
            "",
        ] {
            assert!(!trusted_owner(other), "{other}");
        }
    }

    #[test]
    fn a_legacy_junction_is_kept_only_while_it_points_inside_the_profile() {
        let profile = Path::new("C:\\Users\\RaikerSandbox");
        assert!(inside(
            Path::new("C:\\Users\\RaikerSandbox\\AppData\\Local"),
            profile
        ));
        assert!(inside(Path::new("c:\\users\\raikersandbox"), profile));
        assert!(!inside(
            Path::new("C:\\Users\\RaikerSandbox1\\AppData"),
            profile
        ));
        assert!(!inside(Path::new("C:\\ProgramData\\planted"), profile));
        assert!(!inside(Path::new("D:\\Users\\RaikerSandbox"), profile));
    }

    #[test]
    fn a_handle_counts_as_its_entry_only_when_no_link_moved_it() {
        let path = Path::new("C:\\RaikerSandbox\\copy\\src");
        assert!(same_path(path, "\\\\?\\C:\\RaikerSandbox\\copy\\src"));
        assert!(same_path(path, "\\\\?\\c:\\raikersandbox\\COPY\\src\\"));
        assert!(!same_path(path, "\\\\?\\C:\\Users\\Rahul\\src"));
        assert!(!same_path(path, "\\\\?\\C:\\RaikerSandbox\\copy\\src2"));
        assert!(same_path(
            Path::new("\\\\server\\share\\a"),
            "\\\\?\\UNC\\server\\share\\a"
        ));
    }

    #[test]
    fn a_copy_is_listed_through_its_handle_and_a_swapped_junction_is_refused() {
        let root = std::env::temp_dir().join(format!("raiker-walk-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(root.join("inner")).unwrap();
        // CI's temp folder sits under an 8.3 short name; use the long form
        // the handle reports.
        let long = fs::canonicalize(&root).unwrap();
        let long = long.to_string_lossy();
        let root = PathBuf::from(long.strip_prefix("\\\\?\\").unwrap_or(&long));
        fs::write(root.join("inner").join("a.txt"), "a").unwrap();
        fs::write(root.join("b.txt"), "b").unwrap();
        let handle = Entry::open_exact(&root, FILE_LIST_DIRECTORY).unwrap();
        let mut names: Vec<String> = handle.list().unwrap().into_iter().map(|(n, _)| n).collect();
        names.sort();
        assert_eq!(names, ["b.txt", "inner"]);
        drop(handle);
        // A junction standing where a folder was listed: opening "through" it
        // resolves elsewhere and is refused.
        let outside = std::env::temp_dir().join(format!("raiker-walk-out-{}", std::process::id()));
        let _ = fs::remove_dir_all(&outside);
        fs::create_dir_all(&outside).unwrap();
        fs::write(outside.join("secret.txt"), "s").unwrap();
        let link = root.join("swapped");
        let made = std::process::Command::new("cmd")
            .args(["/c", "mklink", "/J"])
            .arg(&link)
            .arg(&outside)
            .output()
            .unwrap();
        assert!(made.status.success());
        assert_eq!(
            Entry::open_exact(&link.join("secret.txt"), READ_CONTROL)
                .err()
                .as_deref(),
            Some("native_sandbox_account_copy_moved")
        );
        let _ = fs::remove_dir(&link);
        let _ = fs::remove_dir_all(&root);
        let _ = fs::remove_dir_all(&outside);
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
