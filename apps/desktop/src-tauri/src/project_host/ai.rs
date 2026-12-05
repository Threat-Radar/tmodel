//! Operation-scoped AI IPC and the native pending-save journal.

use super::*;
use std::fs::File;

const SMALL_REQUEST: usize = 16 * 1024;
const SAVE_REQUEST: usize = 32 * 1024 * 1024 + 64 * 1024;
const JOURNAL_LIMIT: u64 = 16 * 1024;

#[derive(Clone, Copy, Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum AiOperation {
    Status,
    Generate,
    Save,
    Lookup,
}

impl AiOperation {
    fn route(self) -> (&'static str, &'static str) {
        match self {
            Self::Status => ("GET", "/ai/status"),
            Self::Generate => ("POST", "/ai/project/generate"),
            Self::Save => ("POST", "/ai/project/save"),
            Self::Lookup => ("POST", "/ai/project/lookup"),
        }
    }

    fn timeout(self) -> Duration {
        Duration::from_secs(match self {
            Self::Status => 12,
            Self::Generate => 300,
            Self::Save | Self::Lookup => 30,
        })
    }

    fn encode(self, request: &Value) -> Result<Vec<u8>, SendFailure> {
        if self == Self::Status {
            return Ok(Vec::new());
        }
        if self == Self::Save
            && !request
                .get("model_text")
                .and_then(Value::as_str)
                .is_some_and(|text| !text.is_empty() && text.len() <= MAX_MODEL_TEXT)
        {
            return Err(SendFailure::refused(
                "The proposal draft is missing or too large.",
            ));
        }
        let payload = serde_json::to_vec(request)
            .map_err(|_| SendFailure::refused("The AI request could not be encoded."))?;
        let limit = if self == Self::Save {
            SAVE_REQUEST
        } else {
            SMALL_REQUEST
        };
        if payload.len() > limit {
            return Err(SendFailure::refused("The AI request is too large."));
        }
        Ok(payload)
    }
}

struct AiConnection {
    socket: VerifiedEngineConnection,
    credentials: HostCredentials,
    operation: AiOperation,
    deadline: Instant,
}

impl Resource for AiConnection {
    fn close(self: Arc<Self>) {
        self.socket.cancel();
    }
}

#[derive(Serialize)]
pub struct SendFailure {
    refused: bool,
    message: String,
}

impl SendFailure {
    fn refused(message: impl Into<String>) -> Self {
        Self {
            refused: true,
            message: message.into(),
        }
    }

    fn unknown(message: impl Into<String>) -> Self {
        Self {
            refused: false,
            message: message.into(),
        }
    }
}

#[tauri::command]
pub async fn open_ai_connection(
    window: WebviewWindow,
    app: AppHandle,
    operation: AiOperation,
) -> Result<ResourceId, String> {
    let deadline = Instant::now() + operation.timeout();
    trusted_window(&window)?;
    if !app.state::<EngineState>().owned() {
        return Err("unverified_engine".into());
    }
    let credentials = app.state::<ProjectHostState>().credentials()?;
    let socket = tauri::async_runtime::spawn_blocking({
        let credentials = credentials.clone();
        move || {
            let scope = if operation == AiOperation::Status {
                "Project"
            } else {
                "Ai"
            };
            open_verified_connection(ENGINE_PORT, &credentials, scope, deadline)
        }
    })
    .await
    .map_err(|_| "unverified_engine".to_string())??;
    if !app.state::<EngineState>().owned() {
        return Err("unverified_engine".into());
    }
    Ok(window.resources_table().add(AiConnection {
        socket,
        credentials,
        operation,
        deadline,
    }))
}

#[tauri::command]
pub async fn send_ai_operation(
    window: WebviewWindow,
    app: AppHandle,
    connection: ResourceId,
    operation: AiOperation,
    request: Value,
) -> Result<EngineAnswer, SendFailure> {
    trusted_window(&window).map_err(SendFailure::refused)?;
    if !app.state::<EngineState>().owned() {
        return Err(SendFailure::refused("The desktop engine is unavailable."));
    }
    let connection = window
        .resources_table()
        .get::<AiConnection>(connection)
        .map_err(|_| SendFailure::refused("The verified AI connection is unavailable."))?;
    if connection.operation != operation {
        return Err(SendFailure::refused(
            "This connection belongs to another AI operation.",
        ));
    }
    tauri::async_runtime::spawn_blocking(move || {
        let socket = connection.socket.take().map_err(SendFailure::refused)?;
        let payload = operation.encode(&request)?;
        remaining(connection.deadline)
            .map_err(|_| SendFailure::refused("The AI request expired before sending."))?;
        if matches!(operation, AiOperation::Save | AiOperation::Lookup) {
            let revision_field = if operation == AiOperation::Save {
                "expected_revision"
            } else {
                "revision"
            };
            let identity =
                PendingSave::from_request(&request, revision_field).ok_or_else(|| {
                    SendFailure::refused("The proposal save identifiers are invalid.")
                })?;
            let host = app.state::<ProjectHostState>();
            let folder = host
                .folder(&identity.project_id)
                .map_err(SendFailure::refused)?;
            let journal = journal_directory(&app).map_err(SendFailure::refused)?;
            let _guard = host
                .journal_lock
                .lock()
                .map_err(|_| SendFailure::refused("Pending proposal saves are unavailable."))?;
            if operation == AiOperation::Save {
                // Publish the recovery record before writing any operation bytes.
                let entry = JournalEntry::new(identity, folder).map_err(SendFailure::refused)?;
                record_pending(&journal, entry)?;
            } else {
                let path = identity
                    .journal_file(&journal)
                    .ok_or_else(|| SendFailure::refused("Invalid proposal save identifiers."))?;
                let entry = read_entry(&path)
                    .map_err(SendFailure::refused)?
                    .filter(|entry| entry.identity == identity)
                    .ok_or_else(|| {
                        SendFailure::refused("This proposal save is no longer tracked.")
                    })?;
                if !entry.matches_folder(&folder) {
                    return Err(SendFailure::refused(
                        "Open the original project folder to check this proposal save.",
                    ));
                }
            }
        }
        drop(request);
        let (method, route) = operation.route();
        send_authenticated(
            &socket,
            ENGINE_PORT,
            &connection.credentials.token,
            (method, route),
            &payload,
            connection.deadline,
            MAX_RESPONSE,
        )
        .map_err(|error| SendFailure::unknown(error.message()))
    })
    .await
    .map_err(|_| SendFailure::unknown("The AI operation did not finish."))?
}

#[derive(Clone, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PendingSave {
    project_id: String,
    revision: String,
    operation_id: String,
}

impl PendingSave {
    fn from_request(request: &Value, revision_field: &str) -> Option<Self> {
        let identity = Self {
            project_id: request.get("model_id")?.as_str()?.to_owned(),
            revision: request.get(revision_field)?.as_str()?.to_owned(),
            operation_id: request.get("operation_id")?.as_str()?.to_owned(),
        };
        identity.valid().then_some(identity)
    }

    fn valid(&self) -> bool {
        valid_model_id(&self.project_id)
            && self.project_id.starts_with("project:")
            && self.revision.strip_prefix('v').is_some_and(|number| {
                number.len() >= 3
                    && number.bytes().all(|byte| byte.is_ascii_digit())
                    && number
                        .parse::<u64>()
                        .is_ok_and(|value| format!("v{value:03}") == self.revision)
            })
            && self.operation_id.len() == 36
            && self.operation_id.bytes().enumerate().all(|(i, byte)| {
                if matches!(i, 8 | 13 | 18 | 23) {
                    byte == b'-'
                } else {
                    byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)
                }
            })
    }

    fn journal_file(&self, directory: &Path) -> Option<PathBuf> {
        self.valid()
            .then(|| directory.join(format!("{}.json", &self.project_id[8..])))
    }
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct JournalEntry {
    identity: PendingSave,
    folder: PathBuf,
    device: u64,
    inode: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum RecoveryProblem {
    FolderUnavailable,
    IdentityChanged,
    ProjectUnreadable,
    Temporary,
    NoLongerPending,
    OriginalAvailable,
}

impl JournalEntry {
    fn new(identity: PendingSave, folder: PathBuf) -> Result<Self, String> {
        let (device, inode) =
            Self::folder_identity(&folder).ok_or("The pending project's folder is unavailable.")?;
        Ok(Self {
            identity,
            folder,
            device,
            inode,
        })
    }

    fn folder_identity(folder: &Path) -> Option<(u64, u64)> {
        let metadata = fs::symlink_metadata(folder).ok()?;
        metadata.is_dir().then(|| (metadata.dev(), metadata.ino()))
    }

    fn original_folder(&self) -> Result<(), RecoveryProblem> {
        match fs::symlink_metadata(&self.folder) {
            Ok(metadata)
                if metadata.is_dir()
                    && (metadata.dev(), metadata.ino()) == (self.device, self.inode) =>
            {
                Ok(())
            }
            Ok(_) => Err(RecoveryProblem::IdentityChanged),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                Err(RecoveryProblem::FolderUnavailable)
            }
            Err(_) => Err(RecoveryProblem::ProjectUnreadable),
        }
    }

    fn matches_folder(&self, folder: &Path) -> bool {
        Self::folder_identity(folder) == Some((self.device, self.inode))
    }
}

fn journal_directory(app: &AppHandle) -> Result<PathBuf, String> {
    let directory = app
        .path()
        .app_local_data_dir()
        .map_err(|_| "Cannot find the desktop data directory.")?
        .join("pending-ai-saves");
    match fs::DirBuilder::new().mode(0o700).create(&directory) {
        Ok(()) => {}
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {}
        Err(_) => return Err("Cannot open the pending proposal saves directory.".into()),
    }
    let metadata = fs::symlink_metadata(&directory)
        .map_err(|_| "Cannot read the pending proposal saves directory.")?;
    // SAFETY: getuid returns the real process UID without preconditions.
    if !metadata.is_dir()
        || metadata.uid() != unsafe { libc::getuid() }
        || metadata.mode() & 0o077 != 0
    {
        return Err("Pending proposal saves require a private desktop data directory.".into());
    }
    Ok(directory)
}

fn record_pending(directory: &Path, entry: JournalEntry) -> Result<(), SendFailure> {
    let refused = || SendFailure::refused("Cannot record this proposal save before sending it.");
    let destination = entry.identity.journal_file(directory).ok_or_else(refused)?;
    let temporary = directory.join(format!(
        ".pending-{}",
        random_hex(16).map_err(SendFailure::refused)?
    ));
    let bytes = serde_json::to_vec(&entry).map_err(|_| refused())?;
    if bytes.len() as u64 > JOURNAL_LIMIT {
        return Err(SendFailure::refused(
            "The project folder path is too long to recover a save.",
        ));
    }
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&temporary)
        .map_err(|_| refused())?;
    let result = file
        .write_all(&bytes)
        .and_then(|()| file.sync_all())
        // Linking publishes the complete record without replacing an unresolved operation.
        .and_then(|()| fs::hard_link(&temporary, destination));
    let _ = fs::remove_file(&temporary);
    if let Err(error) = result {
        return Err(if error.kind() == std::io::ErrorKind::AlreadyExists {
            SendFailure::refused(
                "This project has a pending proposal save. Reopen the app to recover it.",
            )
        } else {
            refused()
        });
    }
    File::open(directory)
        .and_then(|dir| dir.sync_all())
        .map_err(|_| {
            SendFailure::unknown(
                "Cannot confirm the proposal save record is durable. Check the save outcome.",
            )
        })
}

fn read_entry(path: &Path) -> Result<Option<JournalEntry>, String> {
    let file = match OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
    {
        Ok(file) => file,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(_) => return Err("Cannot open the pending proposal save record.".into()),
    };
    let metadata = file
        .metadata()
        .map_err(|_| "Cannot read the pending proposal save record.")?;
    // SAFETY: getuid returns the real process UID without preconditions.
    if !metadata.is_file()
        || metadata.uid() != unsafe { libc::getuid() }
        || metadata.mode() & 0o077 != 0
        || metadata.len() > JOURNAL_LIMIT
    {
        return Err("The pending proposal save record is invalid.".into());
    }
    let entry: JournalEntry = serde_json::from_reader(file.take(JOURNAL_LIMIT + 1))
        .map_err(|_| "Cannot read the pending proposal save record.")?;
    if entry
        .identity
        .journal_file(path.parent().ok_or("Invalid proposal save location.")?)
        .as_deref()
        != Some(path)
        || !entry.folder.is_absolute()
    {
        return Err("The pending proposal save record is invalid.".into());
    }
    Ok(Some(entry))
}

#[tauri::command]
pub async fn pending_ai_saves(
    window: WebviewWindow,
    app: AppHandle,
) -> Result<Vec<PendingSave>, String> {
    trusted_window(&window)?;
    let directory = journal_directory(&app)?;
    let mut results = Vec::new();
    for item in fs::read_dir(directory).map_err(|_| "Cannot read pending proposal saves.")? {
        let item = item.map_err(|_| "Cannot read pending proposal saves.")?;
        if item.path().extension().is_some_and(|ext| ext == "json") {
            if let Some(entry) = read_entry(&item.path())? {
                results.push(entry.identity);
            }
        }
    }
    results.sort_by(|a, b| a.project_id.cmp(&b.project_id));
    Ok(results)
}

fn pending_entry(app: &AppHandle, pending: &PendingSave) -> Result<JournalEntry, RecoveryProblem> {
    let directory = journal_directory(app).map_err(|_| RecoveryProblem::Temporary)?;
    let path = pending
        .journal_file(&directory)
        .ok_or(RecoveryProblem::NoLongerPending)?;
    read_entry(&path)
        .map_err(|_| RecoveryProblem::Temporary)?
        .filter(|entry| entry.identity == *pending)
        .ok_or(RecoveryProblem::NoLongerPending)
}

#[tauri::command]
pub async fn check_pending_ai_project(
    window: WebviewWindow,
    app: AppHandle,
    pending: PendingSave,
) -> Result<(), RecoveryProblem> {
    trusted_window(&window).map_err(|_| RecoveryProblem::Temporary)?;
    let entry = pending_entry(&app, &pending)?;
    if app
        .state::<ProjectHostState>()
        .folder(&pending.project_id)
        .is_ok_and(|folder| entry.matches_folder(&folder))
    {
        return Ok(());
    }
    entry.original_folder()
}

#[tauri::command]
pub async fn reopen_pending_ai_project(
    window: WebviewWindow,
    app: AppHandle,
    pending: PendingSave,
) -> Result<String, RecoveryProblem> {
    let credentials =
        owned_project_credentials(&window, &app).map_err(|_| RecoveryProblem::Temporary)?;
    let entry = pending_entry(&app, &pending)?;
    tauri::async_runtime::spawn_blocking(move || {
        entry.original_folder()?;
        // Read the same project metadata that workspace validates without following
        // a link or blocking on something other than a regular file.
        let file = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(entry.folder.join("project.json"))
            .map_err(|_| RecoveryProblem::ProjectUnreadable)?;
        if !file
            .metadata()
            .is_ok_and(|metadata| metadata.is_file() && metadata.len() <= MAX_RESPONSE)
        {
            return Err(RecoveryProblem::ProjectUnreadable);
        }
        let metadata: Value = serde_json::from_reader(file.take(MAX_RESPONSE))
            .map_err(|_| RecoveryProblem::ProjectUnreadable)?;
        if metadata.get("id").and_then(Value::as_str) != Some(pending.project_id.as_str()) {
            return Err(RecoveryProblem::ProjectUnreadable);
        }
        let model = project_call(
            &credentials,
            "/workspace/host/open-project",
            json!({"path": entry.folder}),
        )
        .map_err(|_| RecoveryProblem::Temporary)?;
        if model != pending.project_id {
            return Err(RecoveryProblem::IdentityChanged);
        }
        entry.original_folder()?;
        app.state::<ProjectHostState>()
            .remember_folder(&model, entry.folder)
            .map_err(|_| RecoveryProblem::Temporary)?;
        Ok(model)
    })
    .await
    .map_err(|_| RecoveryProblem::Temporary)?
}

#[tauri::command]
pub async fn forget_pending_ai_save(
    window: WebviewWindow,
    app: AppHandle,
    pending: PendingSave,
) -> Result<(), RecoveryProblem> {
    trusted_window(&window).map_err(|_| RecoveryProblem::Temporary)?;
    let host = app.state::<ProjectHostState>();
    let _guard = host
        .journal_lock
        .lock()
        .map_err(|_| RecoveryProblem::Temporary)?;
    let entry = pending_entry(&app, &pending)?;
    if host
        .folder(&pending.project_id)
        .is_ok_and(|folder| entry.matches_folder(&folder))
    {
        return Err(RecoveryProblem::OriginalAvailable);
    }
    forget_pending(
        &journal_directory(&app).map_err(|_| RecoveryProblem::Temporary)?,
        &entry,
    )
}

fn forget_pending(directory: &Path, entry: &JournalEntry) -> Result<(), RecoveryProblem> {
    match entry.original_folder() {
        Err(RecoveryProblem::FolderUnavailable | RecoveryProblem::IdentityChanged) => {}
        Err(problem) => return Err(problem),
        Ok(()) => return Err(RecoveryProblem::OriginalAvailable),
    }
    let path = entry
        .identity
        .journal_file(directory)
        .ok_or(RecoveryProblem::NoLongerPending)?;
    remove_pending(directory, &path).map_err(|_| RecoveryProblem::Temporary)
}

fn remove_pending(directory: &Path, path: &Path) -> std::io::Result<()> {
    fs::remove_file(path)?;
    File::open(directory)?.sync_all()
}

#[tauri::command]
pub async fn finish_pending_ai_save(
    window: WebviewWindow,
    app: AppHandle,
    pending: PendingSave,
) -> Result<(), String> {
    trusted_window(&window)?;
    let host = app.state::<ProjectHostState>();
    let _guard = host
        .journal_lock
        .lock()
        .map_err(|_| "Pending proposal saves are unavailable.")?;
    let directory = journal_directory(&app)?;
    let path = pending
        .journal_file(&directory)
        .ok_or("Invalid proposal save identifiers.")?;
    if let Some(entry) = read_entry(&path)? {
        if entry.identity != pending {
            return Err("A different proposal save is pending for this project.".into());
        }
        remove_pending(&directory, &path)
            .map_err(|_| "Cannot clear the resolved proposal save record.")?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    fn credentials() -> HostCredentials {
        HostCredentials {
            token: "native-ai-test-token".into(),
            identity: "test-only".into(),
        }
    }

    fn headers(reader: &mut impl BufRead) -> String {
        let mut headers = String::new();
        while !headers.ends_with("\r\n\r\n") {
            assert_ne!(reader.read_line(&mut headers).unwrap(), 0);
        }
        headers
    }

    fn respond(socket: &mut TcpStream, connection: &str, body: &Value) {
        let body = body.to_string();
        write!(
            socket,
            "HTTP/1.0 200 OK\r\nConnection: {connection}\r\nContent-Length: {}\r\n\r\n{body}",
            body.len()
        )
        .unwrap();
    }

    #[test]
    fn each_ai_route_only_uses_its_own_proved_socket() {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let exact = "a: Café\r\nb: \"😺\"  \r\n";
        let operations = [
            AiOperation::Status,
            AiOperation::Generate,
            AiOperation::Save,
            AiOperation::Lookup,
        ];
        let server = std::thread::spawn(move || {
            let mut seen = std::collections::HashSet::new();
            for operation in operations {
                let (socket, _) = listener.accept().unwrap();
                socket
                    .set_read_timeout(Some(Duration::from_secs(3)))
                    .unwrap();
                let mut reader = BufReader::new(socket);
                let probe = headers(&mut reader);
                assert!(probe.starts_with("GET /host/health?challenge="));
                assert!(probe.contains("\r\nX-Tmodel-Ai: 1\r\n"));
                assert!(!probe.contains("Authorization"));
                assert!(!probe.contains("Origin"));
                let challenge = probe.split(['=', ' ']).nth(2).unwrap();
                assert!(seen.insert(challenge.to_owned()));
                let mut mac =
                    Hmac::<Sha256>::new_from_slice(credentials().token.as_bytes()).unwrap();
                mac.update(PROOF_DOMAIN);
                mac.update(challenge.as_bytes());
                let proof = format!("{:x}", mac.finalize().into_bytes());
                respond(
                    reader.get_mut(),
                    "keep-alive",
                    &json!({"challenge": challenge, "proof": proof}),
                );
                let (method, route) = operation.route();
                let request = headers(&mut reader);
                assert!(request.starts_with(&format!("{method} {route} HTTP/1.0\r\n")));
                assert!(request.contains(&format!("Host: 127.0.0.1:{port}\r\n")));
                assert!(request.contains("Authorization: Bearer native-ai-test-token\r\n"));
                assert!(request.contains("Connection: close\r\n"));
                assert!(!request.contains("Origin"));
                let length = request
                    .lines()
                    .find_map(|line| line.strip_prefix("Content-Length: "))
                    .unwrap()
                    .parse::<usize>()
                    .unwrap();
                let mut body = vec![0; length];
                reader.read_exact(&mut body).unwrap();
                if operation == AiOperation::Status {
                    assert!(body.is_empty());
                } else {
                    let body: Value = serde_json::from_slice(&body).unwrap();
                    if operation == AiOperation::Save {
                        assert_eq!(body["model_text"], exact);
                    } else {
                        assert_eq!(body["revision"], "v001");
                    }
                }
                respond(reader.get_mut(), "close", &json!({"text": exact}));
                assert_eq!(reader.read(&mut [0; 1]).unwrap(), 0);
            }
        });
        for operation in operations {
            let deadline = Instant::now() + operation.timeout();
            let connection =
                open_verified_connection(port, &credentials(), "Ai", deadline).unwrap();
            let socket = connection.take().unwrap();
            assert!(connection.take().is_err());
            let body = if operation == AiOperation::Save {
                json!({"model_text": exact})
            } else {
                json!({"revision": "v001"})
            };
            let payload = operation.encode(&body).ok().unwrap();
            let (method, route) = operation.route();
            let answer = send_authenticated(
                &socket,
                port,
                &credentials().token,
                (method, route),
                &payload,
                deadline,
                MAX_RESPONSE,
            )
            .unwrap();
            assert_eq!(answer.body["text"], exact);
            connection.cancel();
        }
        server.join().unwrap();
    }

    #[test]
    fn enforces_request_and_draft_byte_limits_before_writing() {
        for operation in [AiOperation::Generate, AiOperation::Lookup] {
            let within = json!({"padding": "z".repeat(SMALL_REQUEST - 14)});
            assert_eq!(operation.encode(&within).ok().unwrap().len(), SMALL_REQUEST);
            let beyond = json!({"padding": "z".repeat(SMALL_REQUEST - 13)});
            assert!(operation.encode(&beyond).is_err());
        }
        assert!(AiOperation::Save
            .encode(&json!({"model_text": "é".repeat(MAX_MODEL_TEXT / 2)}))
            .is_ok());
        assert!(AiOperation::Save
            .encode(&json!({"model_text": "é".repeat(MAX_MODEL_TEXT / 2 + 1)}))
            .is_err());
        assert!(AiOperation::Save
            .encode(&json!({"model_text": "\n".repeat(MAX_MODEL_TEXT),
            "extra": "a".repeat(64 * 1024)}))
            .is_err());
    }

    #[test]
    fn forgetting_requires_the_original_folder_to_be_missing_or_replaced() {
        let root =
            std::env::temp_dir().join(format!("tmodel-forget-test-{}", random_hex(12).unwrap()));
        fs::create_dir(&root).unwrap();
        let project = root.join("original");
        fs::create_dir(&project).unwrap();
        let pending = PendingSave {
            project_id: format!("project:{}", "a".repeat(32)),
            revision: "v001".into(),
            operation_id: "01234567-0123-4567-89ab-0123456789ab".into(),
        };
        let journal = root.join("journal");
        fs::create_dir(&journal).unwrap();
        let entry = JournalEntry::new(pending.clone(), project.clone()).unwrap();
        assert!(record_pending(&journal, entry).is_ok());
        let path = pending.journal_file(&journal).unwrap();
        let reopened = read_entry(&path).unwrap().unwrap();
        assert_eq!(
            forget_pending(&journal, &reopened),
            Err(RecoveryProblem::OriginalAvailable)
        );
        let moved = root.join("renamed");
        fs::rename(&project, &moved).unwrap();
        assert_eq!(
            reopened.original_folder(),
            Err(RecoveryProblem::FolderUnavailable)
        );
        assert!(reopened.matches_folder(&moved));
        assert!(read_entry(&path).unwrap().is_some());
        fs::create_dir(&project).unwrap();
        assert_eq!(
            reopened.original_folder(),
            Err(RecoveryProblem::IdentityChanged)
        );
        assert!(forget_pending(&journal, &reopened).is_ok());
        assert!(read_entry(&path).unwrap().is_none());
        assert!(project.is_dir() && moved.is_dir());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn journal_is_private_and_recovers_exact_identity_without_a_draft() {
        let folder =
            std::env::temp_dir().join(format!("tmodel-ai-test-{}", random_hex(16).unwrap()));
        let journal = folder.join("journal");
        fs::create_dir_all(&journal).unwrap();
        let pending = PendingSave {
            project_id: format!("project:{}", "a".repeat(32)),
            revision: "v001".into(),
            operation_id: "00000000-0000-4000-8000-000000000001".into(),
        };
        let path = pending.journal_file(&journal).unwrap();
        assert!(record_pending(
            &journal,
            JournalEntry::new(pending.clone(), folder.clone()).unwrap()
        )
        .is_ok());
        assert_eq!(fs::metadata(&path).unwrap().mode() & 0o777, 0o600);
        let other = PendingSave {
            operation_id: "00000000-0000-4000-8000-000000000002".into(),
            ..pending.clone()
        };
        assert!(
            record_pending(&journal, JournalEntry::new(other, folder.clone()).unwrap()).is_err()
        );
        let persisted = read_entry(&path).unwrap().unwrap();
        assert!(persisted.identity == pending);
        assert!(persisted.matches_folder(&folder));
        assert!(!persisted.matches_folder(&journal));
        let raw = fs::read_to_string(&path).unwrap();
        assert!(!raw.contains("model_text"));
        assert!(!raw.contains("token"));
        fs::remove_dir_all(folder).unwrap();
    }
}
