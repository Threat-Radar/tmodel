//! Native grants for #288 projects and #289 review sessions (#290's host contract).

pub mod ai;

use std::collections::HashMap;
use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{Ipv4Addr, Shutdown, SocketAddr, TcpStream};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use hmac::{Hmac, Mac};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::Sha256;
use tauri::{AppHandle, Manager, Resource, ResourceId, WebviewWindow};
use tauri_plugin_dialog::{DialogExt, FilePath};

use crate::engine::{EngineState, ENGINE_PORT};

const PROOF_DOMAIN: &[u8] = b"tmodel-host-session-v1:";
const MAX_RESPONSE: u64 = 32 * 1024 * 1024;
// Review refresh/save answers contain several projections of the same 16 MiB model.
const MAX_REVIEW_RESPONSE: u64 = 64 * 1024 * 1024;
const WORKSPACE_TIMEOUT: Duration = Duration::from_secs(30);
const REVIEW_TIMEOUT: Duration = Duration::from_secs(60);
const MAX_MODEL_TEXT: usize = 16 * 1024 * 1024;
const MAX_RESPONSE_HEADERS: u64 = 4096;
const MAX_PROOF_RESPONSE: u64 = 4096;

// Intentionally neither Debug nor Serialize: credentials must not enter logs.
#[derive(Clone)]
pub struct HostCredentials {
    pub token: String,
    pub identity: String,
}

#[derive(Default)]
pub struct ProjectHostState {
    credentials: Mutex<Option<HostCredentials>>,
    folders: Mutex<HashMap<String, PathBuf>>,
    journal_lock: Mutex<()>,
}

impl ProjectHostState {
    fn remember_folder(&self, model: &str, path: PathBuf) -> Result<(), String> {
        self.folders
            .lock()
            .map_err(|_| "Project folders are unavailable.")?
            .insert(model.to_owned(), path);
        Ok(())
    }

    fn folder(&self, model: &str) -> Result<PathBuf, String> {
        self.folders
            .lock()
            .map_err(|_| "Project folders are unavailable.")?
            .get(model)
            .cloned()
            .ok_or_else(|| "Open the project folder before saving.".into())
    }
}

impl ProjectHostState {
    pub fn initialize(&self, directory: &Path) -> Result<HostCredentials, String> {
        let credentials = HostCredentials {
            token: random_hex(32)?,
            identity: reviewer_identity(directory)?,
        };
        *self
            .credentials
            .lock()
            .map_err(|_| "Project session is unavailable.")? = Some(credentials.clone());
        Ok(credentials)
    }

    pub fn clear(&self) {
        if let Ok(mut value) = self.credentials.lock() {
            *value = None;
        }
        if let Ok(mut folders) = self.folders.lock() {
            folders.clear();
        }
    }

    fn credentials(&self) -> Result<HostCredentials, String> {
        self.credentials
            .lock()
            .map_err(|_| "Project session is unavailable.")?
            .clone()
            .ok_or_else(|| "This engine has no desktop project session.".into())
    }
}

fn random_hex(bytes: usize) -> Result<String, String> {
    let mut value = vec![0; bytes];
    getrandom::fill(&mut value).map_err(|_| "Cannot initialize a private project session.")?;
    Ok(value.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn reviewer_identity(directory: &Path) -> Result<String, String> {
    fs::create_dir_all(directory).map_err(|_| "Cannot open the desktop identity directory.")?;
    let path = directory.join("reviewer-id");
    let generated = random_hex(16)?;
    match OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&path)
    {
        Ok(mut file) => {
            file.write_all(generated.as_bytes())
                .and_then(|()| file.sync_all())
                .map_err(|_| "Cannot save the desktop reviewer identity.")?;
        }
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {}
        Err(_) => return Err("Cannot save the desktop reviewer identity.".into()),
    }
    let metadata = fs::symlink_metadata(&path).map_err(|_| "Cannot read the desktop identity.")?;
    // SAFETY: getuid has no preconditions; it returns this process's real OS uid.
    let uid = unsafe { libc::getuid() };
    if !metadata.is_file() || metadata.uid() != uid || metadata.mode() & 0o077 != 0 {
        return Err("The desktop identity must be a private file owned by this OS user.".into());
    }
    let mut identity = String::new();
    OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(&path)
        .and_then(|file| file.take(65).read_to_string(&mut identity))
        .map_err(|_| "Cannot read the desktop identity.")?;
    if identity.len() != 32
        || !identity
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    {
        return Err("The saved desktop identity is invalid.".into());
    }
    Ok(format!("party:local:{identity}:{uid}"))
}

fn raw_request(
    port: u16,
    method: &str,
    route: &str,
    token: Option<&str>,
    body: &Value,
) -> Result<(u16, Value), String> {
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut socket = TcpStream::connect_timeout(&address, Duration::from_millis(500))
        .map_err(|_| "The desktop engine is not available.")?;
    socket
        .set_read_timeout(Some(Duration::from_secs(30)))
        .map_err(|_| "Cannot read from the engine.")?;
    socket
        .set_write_timeout(Some(Duration::from_secs(5)))
        .map_err(|_| "Cannot write to the engine.")?;
    let payload = if method == "POST" {
        serde_json::to_vec(body).map_err(|_| "Invalid project request.")?
    } else {
        Vec::new()
    };
    let authorization = token
        .map(|value| format!("Authorization: Bearer {value}\r\n"))
        .unwrap_or_default();
    let header = format!("{method} {route} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n{authorization}Content-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", payload.len());
    socket
        .write_all(header.as_bytes())
        .and_then(|()| socket.write_all(&payload))
        .map_err(|_| "The engine request failed.")?;
    let mut response = Vec::new();
    socket
        .take(MAX_RESPONSE + 1)
        .read_to_end(&mut response)
        .map_err(|_| "The engine response failed.")?;
    if response.len() as u64 > MAX_RESPONSE {
        return Err("The engine response is too large.".into());
    }
    let offset = response
        .windows(4)
        .position(|part| part == b"\r\n\r\n")
        .ok_or("The engine returned an invalid HTTP response.")?;
    let status = std::str::from_utf8(&response[..offset])
        .ok()
        .and_then(|headers| headers.lines().next())
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|code| code.parse::<u16>().ok())
        .ok_or("The engine returned an invalid status.")?;
    let answer: Value = serde_json::from_slice(&response[offset + 4..])
        .map_err(|_| "The engine returned invalid JSON.")?;
    Ok((status, answer))
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
enum TransportError {
    Connection,
    Ownership,
    NotEnabled,
    Timeout,
    Oversized,
    Malformed,
    Cancelled,
    InvalidRequest,
}

impl TransportError {
    fn io(error: &std::io::Error) -> Self {
        match error.kind() {
            std::io::ErrorKind::TimedOut | std::io::ErrorKind::WouldBlock => Self::Timeout,
            _ => Self::Connection,
        }
    }

    fn message(self) -> &'static str {
        match self {
            Self::Connection => "The local engine connection closed or could not be opened.",
            Self::Ownership => "The desktop app could not verify the local engine session.",
            Self::NotEnabled => "This operation is disabled in the local engine.",
            Self::Timeout => "The local engine request timed out.",
            Self::Oversized => "The engine response is too large.",
            Self::Malformed => "The engine returned an invalid response.",
            Self::Cancelled => "The request was cancelled.",
            Self::InvalidRequest => "The project request is invalid.",
        }
    }
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectRequestError {
    code: TransportError,
    dispatched: bool,
}

impl ProjectRequestError {
    fn before_dispatch(code: TransportError) -> Self {
        Self {
            code,
            dispatched: false,
        }
    }
}

fn verified_project_answer(
    port: u16,
    credentials: &HostCredentials,
    route: &str,
    body: &Value,
    timeout: Duration,
    limit: u64,
) -> Result<EngineAnswer, ProjectRequestError> {
    let deadline = Instant::now() + timeout;
    let connection = prove_connection(port, credentials, "Project", deadline)
        .map_err(ProjectRequestError::before_dispatch)?;
    send_project_answer(
        &connection,
        port,
        credentials,
        ("POST", route),
        body,
        deadline,
        limit,
    )
}

fn send_project_answer(
    connection: &VerifiedEngineConnection,
    port: u16,
    credentials: &HostCredentials,
    (method, route): (&str, &str),
    body: &Value,
    deadline: Instant,
    limit: u64,
) -> Result<EngineAnswer, ProjectRequestError> {
    let stream = connection.take().map_err(|_| {
        ProjectRequestError::before_dispatch(if connection.cancelled.load(Ordering::Acquire) {
            TransportError::Cancelled
        } else {
            TransportError::Connection
        })
    })?;
    let payload = if method == "POST" {
        serde_json::to_vec(body)
            .map_err(|_| ProjectRequestError::before_dispatch(TransportError::InvalidRequest))?
    } else {
        Vec::new()
    };
    remaining(deadline)
        .map_err(|_| ProjectRequestError::before_dispatch(TransportError::Timeout))?;
    send_authenticated(
        &stream,
        port,
        &credentials.token,
        (method, route),
        &payload,
        deadline,
        limit,
    )
    .map_err(|code| ProjectRequestError {
        code: if connection.cancelled.load(Ordering::Acquire) {
            TransportError::Cancelled
        } else {
            code
        },
        dispatched: true,
    })
}

fn verified_project_request(
    port: u16,
    credentials: &HostCredentials,
    route: &str,
    body: &Value,
) -> Result<Value, String> {
    let EngineAnswer {
        status,
        body: answer,
    } = verified_project_answer(
        port,
        credentials,
        route,
        body,
        WORKSPACE_TIMEOUT,
        MAX_RESPONSE,
    )
    .map_err(|failure| failure.code.message())?;
    if !(200..300).contains(&status) {
        let message = answer
            .pointer("/error/message")
            .and_then(Value::as_str)
            .unwrap_or("The project operation failed.");
        if message.contains(&credentials.token) {
            return Err("The project operation failed.".into());
        }
        return Err(message.chars().take(4096).collect());
    }
    Ok(answer)
}

// Imported text is an intermediate source, never a file inside the new project.
// Only this owned private directory is removed, including on early returns.
struct StagedModel {
    directory: PathBuf,
    path: PathBuf,
}

impl StagedModel {
    fn new(text: &str) -> Result<Self, String> {
        if text.trim().is_empty() || text.len() > MAX_MODEL_TEXT {
            return Err("The imported model is empty or too large.".into());
        }
        let directory = std::env::temp_dir().join(format!("tmodel-import-{}", random_hex(16)?));
        fs::DirBuilder::new()
            .mode(0o700)
            .create(&directory)
            .map_err(|_| "Cannot stage the imported model.")?;
        let staged = Self {
            path: directory.join("imported-model.yaml"),
            directory,
        };
        let mut output = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&staged.path)
            .map_err(|_| "Cannot stage the imported model.")?;
        output
            .write_all(text.as_bytes())
            .and_then(|()| output.sync_all())
            .map_err(|_| "Cannot stage the imported model.")?;
        Ok(staged)
    }
}

impl Drop for StagedModel {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);
        let _ = fs::remove_dir(&self.directory);
    }
}

fn verify_proof(key: &str, challenge: &str, answer: &Value) -> bool {
    if answer.get("challenge").and_then(Value::as_str) != Some(challenge) {
        return false;
    }
    let Some(proof) = answer.get("proof").and_then(Value::as_str) else {
        return false;
    };
    if proof.len() != 64
        || !proof
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    {
        return false;
    }
    let Ok(bytes) = (0..proof.len())
        .step_by(2)
        .map(|offset| u8::from_str_radix(&proof[offset..offset + 2], 16))
        .collect::<Result<Vec<_>, _>>()
    else {
        return false;
    };
    let Ok(mut mac) = Hmac::<Sha256>::new_from_slice(key.as_bytes()) else {
        return false;
    };
    mac.update(PROOF_DOMAIN);
    mac.update(challenge.as_bytes());
    mac.verify_slice(&bytes).is_ok()
}

fn verify_engine(port: u16, credentials: &HostCredentials) -> Result<bool, String> {
    let challenge = random_hex(32)?;
    let (status, answer) = raw_request(
        port,
        "GET",
        &format!("/host/health?challenge={challenge}"),
        None,
        &Value::Null,
    )?;
    if status == 503
        && answer.pointer("/error/code").and_then(Value::as_str) == Some("workspace_failure")
    {
        return Ok(false); // Read-only engine: do not delay the home screen.
    }
    if !(200..300).contains(&status) || !verify_proof(&credentials.token, &challenge, &answer) {
        return Err("The service on the engine port is not this desktop session's engine.".into());
    }
    Ok(true)
}

fn trusted_window(window: &WebviewWindow) -> Result<(), String> {
    let url = window
        .url()
        .map_err(|_| "Cannot verify the application window.")?;
    let production = (url.scheme() == "tauri" && url.host_str() == Some("localhost"))
        || (url.scheme() == "https" && url.host_str() == Some("tauri.localhost"));
    let development = cfg!(debug_assertions)
        && url.scheme() == "http"
        && url.port() == Some(1420)
        && matches!(url.host_str(), Some("localhost" | "127.0.0.1"));
    if window.label() != "main" || !(production || development) {
        return Err("Project access is restricted to the desktop application's own window.".into());
    }
    Ok(())
}

#[tauri::command]
pub async fn project_host_session(window: WebviewWindow, app: AppHandle) -> Result<bool, String> {
    trusted_window(&window)?;
    if !app.state::<EngineState>().owned() {
        return Ok(false);
    }
    let Ok(credentials) = app.state::<ProjectHostState>().credentials() else {
        return Ok(false);
    };
    tauri::async_runtime::spawn_blocking(move || {
        let deadline = Instant::now() + Duration::from_secs(60);
        while app.state::<EngineState>().owned() && Instant::now() < deadline {
            match verify_engine(ENGINE_PORT, &credentials) {
                Ok(true) => return Ok(true),
                Ok(false) => return Ok(false),
                Err(_) => {} // Engine startup may still be in progress.
            }
            std::thread::sleep(Duration::from_millis(150));
        }
        Ok(false)
    })
    .await
    .map_err(|_| "The project session could not be verified.".to_string())?
}

/// A socket that has passed the ownership challenge. An operation-specific
/// resource owns it and can consume it once or shut it down during a request.
struct VerifiedEngineConnection {
    verified: Mutex<Option<TcpStream>>,
    cancellation: TcpStream,
    cancelled: AtomicBool,
}

impl VerifiedEngineConnection {
    fn take(&self) -> Result<TcpStream, &'static str> {
        self.verified
            .lock()
            .map_err(|_| "The verified engine connection is unavailable.")?
            .take()
            .ok_or("The verified engine connection was already used.")
    }

    fn cancel(&self) {
        self.cancelled.store(true, Ordering::Release);
        let _ = self.cancellation.shutdown(Shutdown::Both);
    }
}

struct ImportConnection(VerifiedEngineConnection);

impl Resource for ImportConnection {
    fn close(self: Arc<Self>) {
        self.0.cancel();
    }
}

fn verify_import_connection(
    port: u16,
    credentials: &HostCredentials,
) -> Result<ImportConnection, String> {
    let connection =
        open_verified_connection(port, credentials, "Import", Instant::now() + PROOF_TIMEOUT)?;
    connection
        .cancellation
        .set_read_timeout(Some(Duration::from_secs(180)))
        .map_err(|_| "unverified_engine")?;
    connection
        .cancellation
        .set_write_timeout(Some(Duration::from_secs(30)))
        .map_err(|_| "unverified_engine")?;
    Ok(ImportConnection(connection))
}

const PROOF_TIMEOUT: Duration = Duration::from_secs(2);

fn open_verified_connection(
    port: u16,
    credentials: &HostCredentials,
    scope: &str,
    deadline: Instant,
) -> Result<VerifiedEngineConnection, String> {
    prove_connection(port, credentials, scope, deadline).map_err(|error| match error {
        TransportError::NotEnabled => "not_enabled".into(),
        _ => "unverified_engine".into(),
    })
}

fn prove_connection(
    port: u16,
    credentials: &HostCredentials,
    scope: &str,
    deadline: Instant,
) -> Result<VerifiedEngineConnection, TransportError> {
    let deadline = deadline.min(Instant::now() + PROOF_TIMEOUT);
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let socket = TcpStream::connect_timeout(
        &address,
        remaining(deadline)
            .map_err(|error| TransportError::io(&error))?
            .min(Duration::from_millis(500)),
    )
    .map_err(|error| TransportError::io(&error))?;
    let challenge = random_hex(32).map_err(|_| TransportError::Ownership)?;
    let probe = format!("GET /host/health?challenge={challenge} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nX-Tmodel-{scope}: 1\r\n\r\n");
    write_before(&socket, probe.as_bytes(), deadline)
        .map_err(|error| TransportError::io(&error))?;
    let proof = DeadlineReader {
        socket: &socket,
        deadline,
    };
    let (answer, keep_alive) = read_engine_response(proof, MAX_PROOF_RESPONSE)?;
    if answer.status != 200 || !verify_proof(&credentials.token, &challenge, &answer.body) {
        return Err(TransportError::Ownership);
    }
    if !keep_alive {
        return Err(TransportError::NotEnabled);
    }
    Ok(VerifiedEngineConnection {
        cancellation: socket
            .try_clone()
            .map_err(|error| TransportError::io(&error))?,
        verified: Mutex::new(Some(socket)),
        cancelled: AtomicBool::new(false),
    })
}

fn remaining(deadline: Instant) -> std::io::Result<Duration> {
    let remaining = deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() {
        return Err(std::io::ErrorKind::TimedOut.into());
    }
    Ok(remaining)
}

fn write_before(
    mut socket: &TcpStream,
    mut bytes: &[u8],
    deadline: Instant,
) -> std::io::Result<()> {
    while !bytes.is_empty() {
        socket.set_write_timeout(Some(remaining(deadline)?))?;
        let written = socket.write(bytes)?;
        if written == 0 {
            return Err(std::io::ErrorKind::WriteZero.into());
        }
        bytes = &bytes[written..];
    }
    Ok(())
}

fn send_authenticated(
    socket: &TcpStream,
    port: u16,
    token: &str,
    (method, route): (&str, &str),
    payload: &[u8],
    deadline: Instant,
    limit: u64,
) -> Result<EngineAnswer, TransportError> {
    let header = format!("{method} {route} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {token}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", payload.len());
    write_before(socket, header.as_bytes(), deadline)
        .and_then(|()| write_before(socket, payload, deadline))
        .map_err(|error| TransportError::io(&error))?;
    let (answer, _) = read_engine_response(DeadlineReader { socket, deadline }, limit)?;
    remaining(deadline).map_err(|error| TransportError::io(&error))?;
    // The secret is native-only even if a faulty engine reflects it.
    if contains_credential(&answer.body, token) {
        return Err(TransportError::Malformed);
    }
    Ok(answer)
}

fn contains_credential(value: &Value, token: &str) -> bool {
    match value {
        Value::String(value) => value.contains(token),
        Value::Array(items) => items.iter().any(|item| contains_credential(item, token)),
        Value::Object(items) => items
            .iter()
            .any(|(key, value)| key.contains(token) || contains_credential(value, token)),
        _ => false,
    }
}

struct DeadlineReader<'a> {
    socket: &'a TcpStream,
    deadline: Instant,
}

impl Read for DeadlineReader<'_> {
    fn read(&mut self, buffer: &mut [u8]) -> std::io::Result<usize> {
        let remaining = self.deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err(std::io::ErrorKind::TimedOut.into());
        }
        self.socket.set_read_timeout(Some(remaining))?;
        self.socket.read(buffer)
    }
}

fn read_engine_headers(mut headers: impl BufRead) -> Result<(u16, u64, bool), TransportError> {
    let invalid = TransportError::Malformed;
    let mut line = String::new();
    let read_line = |headers: &mut _, line: &mut String| {
        BufRead::read_line(headers, line).map_err(|error| {
            if error.kind() == std::io::ErrorKind::InvalidData {
                TransportError::Malformed
            } else {
                TransportError::io(&error)
            }
        })
    };
    if read_line(&mut headers, &mut line)? == 0 {
        return Err(TransportError::Connection);
    }
    if !line.ends_with("\r\n") {
        return Err(invalid);
    }
    let mut status_line = line.split_ascii_whitespace();
    if !matches!(status_line.next(), Some("HTTP/1.0" | "HTTP/1.1")) {
        return Err(invalid);
    }
    let status = status_line
        .next()
        .ok_or(invalid)?
        .parse()
        .map_err(|_| invalid)?;
    if !(200..=599).contains(&status) {
        return Err(invalid);
    }
    let mut length = None;
    let mut connection = None;
    loop {
        line.clear();
        read_line(&mut headers, &mut line)?;
        let header = line.strip_suffix("\r\n").ok_or(invalid)?;
        if header.is_empty() {
            break;
        }
        let (key, value) = header.split_once(':').ok_or(invalid)?;
        if key.eq_ignore_ascii_case("content-length") {
            let value = value.trim();
            if length.is_some()
                || value.is_empty()
                || !value.bytes().all(|byte| byte.is_ascii_digit())
            {
                return Err(invalid);
            }
            length = Some(
                value
                    .parse::<u64>()
                    .map_err(|_| TransportError::Oversized)?,
            );
        } else if key.eq_ignore_ascii_case("transfer-encoding")
            || (key.eq_ignore_ascii_case("connection")
                && connection
                    .replace(value.trim().eq_ignore_ascii_case("keep-alive"))
                    .is_some())
        {
            return Err(invalid);
        }
    }
    Ok((status, length.ok_or(invalid)?, connection.unwrap_or(false)))
}

#[derive(Serialize)]
pub struct EngineAnswer {
    status: u16,
    body: Value,
}

fn read_engine_response(
    socket: impl Read,
    response_limit: u64,
) -> Result<(EngineAnswer, bool), TransportError> {
    let mut reader = BufReader::new(socket.take(response_limit));
    let (status, length, keep_alive) =
        read_engine_headers((&mut reader).take(MAX_RESPONSE_HEADERS))?;
    let remaining = reader.get_ref().limit() + reader.buffer().len() as u64;
    if length > remaining {
        return Err(TransportError::Oversized);
    }
    let mut response = reader.take(length);
    let body =
        serde_json::from_reader(&mut response).map_err(|error| match error.io_error_kind() {
            Some(kind) => TransportError::io(&kind.into()),
            None => TransportError::Malformed,
        })?;
    if response.limit() != 0 {
        return Err(TransportError::Malformed);
    }
    Ok((EngineAnswer { status, body }, keep_alive))
}

fn send_import(
    connection: &ImportConnection,
    port: u16,
    request: Value,
) -> Result<EngineAnswer, String> {
    // This stream is consumed once. Never reconnect after the proof or retry an upload.
    let mut stream = connection.0.take()?;
    let payload = serde_json::to_vec(&request).map_err(|_| "Invalid import request.")?;
    drop(request);
    let header = format!("POST /import/sbom HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", payload.len());
    stream
        .write_all(header.as_bytes())
        .and_then(|()| stream.write_all(&payload))
        .map_err(|_| "The verified import connection closed.")?;
    drop(payload);
    // Imports already allow the length declared by the verified engine. Future
    // operations should supply the bound from their own response contract.
    let (answer, _) = read_engine_response(stream, u64::MAX).map_err(TransportError::message)?;
    Ok(answer)
}

#[tauri::command]
pub async fn open_import_connection(
    window: WebviewWindow,
    app: AppHandle,
) -> Result<ResourceId, String> {
    trusted_window(&window)?;
    if !app.state::<EngineState>().owned() {
        return Err("unverified_engine".into());
    }
    let credentials = app.state::<ProjectHostState>().credentials()?;
    let connection = tauri::async_runtime::spawn_blocking(move || {
        verify_import_connection(ENGINE_PORT, &credentials)
    })
    .await
    .map_err(|_| "unverified_engine".to_string())??;
    if !app.state::<EngineState>().owned() {
        return Err("unverified_engine".into());
    }
    Ok(window.resources_table().add(connection))
}

#[tauri::command]
pub async fn upload_import(
    window: WebviewWindow,
    app: AppHandle,
    connection: ResourceId,
    request: Value,
) -> Result<EngineAnswer, String> {
    trusted_window(&window)?;
    if !app.state::<EngineState>().owned() {
        return Err("unverified_engine".into());
    }
    let connection = window
        .resources_table()
        .get::<ImportConnection>(connection)
        .map_err(|_| "The verified import connection is unavailable.")?;
    tauri::async_runtime::spawn_blocking(move || send_import(&connection, ENGINE_PORT, request))
        .await
        .map_err(|_| "The import did not finish.".to_string())?
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProjectReadOperation {
    Models,
    Versions,
    Context,
    Refresh,
}

impl ProjectReadOperation {
    fn limits(&self) -> (Duration, u64) {
        match self {
            Self::Context | Self::Refresh => (REVIEW_TIMEOUT, MAX_REVIEW_RESPONSE),
            Self::Models | Self::Versions => (WORKSPACE_TIMEOUT, MAX_RESPONSE),
        }
    }

    fn route(&self, request: &Value) -> Result<(&'static str, String), String> {
        Ok(match self {
            Self::Models => ("GET", "/workspace/models".into()),
            Self::Versions => {
                let model = request
                    .get("model_id")
                    .and_then(Value::as_str)
                    .filter(|id| valid_model_id(id))
                    .ok_or("Choose an opened model.")?;
                ("GET", format!("/workspace/versions?model_id={model}"))
            }
            Self::Context => ("POST", "/reviews/context".into()),
            Self::Refresh => ("POST", "/reviews/refresh".into()),
        })
    }
}

struct ProjectReadConnection {
    socket: VerifiedEngineConnection,
    credentials: HostCredentials,
    operation: ProjectReadOperation,
    deadline: Instant,
}

impl ProjectReadConnection {
    fn read(&self, port: u16, request: &Value) -> Result<EngineAnswer, ProjectRequestError> {
        let (method, route) = self
            .operation
            .route(request)
            .map_err(|_| ProjectRequestError::before_dispatch(TransportError::InvalidRequest))?;
        send_project_answer(
            &self.socket,
            port,
            &self.credentials,
            (method, &route),
            request,
            self.deadline,
            self.operation.limits().1,
        )
    }
}

impl Resource for ProjectReadConnection {
    fn close(self: Arc<Self>) {
        self.socket.cancel();
    }
}

#[tauri::command]
pub async fn open_project_read(
    window: WebviewWindow,
    app: AppHandle,
    operation: ProjectReadOperation,
) -> Result<ResourceId, ProjectRequestError> {
    let credentials = owned_project_credentials(&window, &app)?;
    let connection = tauri::async_runtime::spawn_blocking(move || {
        let deadline = Instant::now() + operation.limits().0;
        let socket = prove_connection(ENGINE_PORT, &credentials, "Project", deadline)
            .map_err(ProjectRequestError::before_dispatch)?;
        Ok::<_, ProjectRequestError>(ProjectReadConnection {
            socket,
            credentials,
            operation,
            deadline,
        })
    })
    .await
    .map_err(|_| ProjectRequestError::before_dispatch(TransportError::Connection))??;
    if !app.state::<EngineState>().owned() {
        return Err(ProjectRequestError::before_dispatch(
            TransportError::Ownership,
        ));
    }
    Ok(window.resources_table().add(connection))
}

#[tauri::command]
pub async fn read_project(
    window: WebviewWindow,
    app: AppHandle,
    connection: ResourceId,
    request: Value,
) -> Result<EngineAnswer, ProjectRequestError> {
    owned_project_credentials(&window, &app)?;
    let connection = window
        .resources_table()
        .get::<ProjectReadConnection>(connection)
        .map_err(|_| ProjectRequestError::before_dispatch(TransportError::Cancelled))?;
    tauri::async_runtime::spawn_blocking(move || connection.read(ENGINE_PORT, &request))
        .await
        .map_err(|_| ProjectRequestError::before_dispatch(TransportError::Connection))?
}

#[tauri::command]
pub async fn save_project_changes(
    window: WebviewWindow,
    app: AppHandle,
    request: Value,
) -> Result<EngineAnswer, ProjectRequestError> {
    let credentials = owned_project_credentials(&window, &app)?;
    tauri::async_runtime::spawn_blocking(move || {
        verified_project_answer(
            ENGINE_PORT,
            &credentials,
            "/reviews/changes",
            &request,
            REVIEW_TIMEOUT,
            MAX_REVIEW_RESPONSE,
        )
    })
    .await
    .map_err(|_| ProjectRequestError {
        code: TransportError::Connection,
        dispatched: true,
    })?
}

fn owned_project_credentials(
    window: &WebviewWindow,
    app: &AppHandle,
) -> Result<HostCredentials, ProjectRequestError> {
    let denied = |_| ProjectRequestError::before_dispatch(TransportError::Ownership);
    trusted_window(window).map_err(denied)?;
    if !app.state::<EngineState>().owned() {
        return Err(ProjectRequestError::before_dispatch(
            TransportError::Ownership,
        ));
    }
    app.state::<ProjectHostState>()
        .credentials()
        .map_err(denied)
}

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "kebab-case", deny_unknown_fields)]
pub enum HostProjectStep {
    OpenProject {},
    OpenFile {},
    CreateProject { from: ProjectStart },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProjectStart {
    source_file: Option<String>,
    model_id: Option<String>,
    model_text: Option<String>,
    name: Option<String>,
}

fn native_path(path: Option<FilePath>) -> Result<Option<PathBuf>, String> {
    path.map(|value| {
        value
            .into_path()
            .map_err(|_| "Select a local folder or YAML file.".to_string())
    })
    .transpose()
}

fn valid_model_id(value: &str) -> bool {
    value
        .strip_prefix("project:")
        .or_else(|| value.strip_prefix("file:"))
        .is_some_and(|id| {
            id.len() == 32
                && id
                    .bytes()
                    .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
        })
}

fn project_call(credentials: &HostCredentials, route: &str, body: Value) -> Result<String, String> {
    let response = verified_project_request(ENGINE_PORT, credentials, route, &body)?;
    response
        .get("model_id")
        .and_then(Value::as_str)
        .filter(|id| valid_model_id(id))
        .map(str::to_owned)
        .ok_or_else(|| "The engine returned no project or file id.".into())
}

#[tauri::command]
pub async fn project_host_step(
    window: WebviewWindow,
    app: AppHandle,
    step: HostProjectStep,
) -> Result<Option<String>, String> {
    trusted_window(&window)?;
    if !app.state::<EngineState>().owned() {
        return Err("This engine has no desktop project session.".into());
    }
    let credentials = app.state::<ProjectHostState>().credentials()?;
    tauri::async_runtime::spawn_blocking(move || {
        // Verify before showing path grants. Each privileged call then proves
        // its own connection before sending credentials or a native path.
        if !verify_engine(ENGINE_PORT, &credentials)? {
            return Err("Project folders are not enabled in this engine.".into());
        }
        let mut staged_model = None;
        let (route, body) = match step {
            HostProjectStep::OpenProject {} => {
                let Some(path) = native_path(
                    app.dialog()
                        .file()
                        .set_title("Open project folder")
                        .blocking_pick_folder(),
                )?
                else {
                    return Ok(None);
                };
                ("/workspace/host/open-project", json!({"path":path}))
            }
            HostProjectStep::OpenFile {} => {
                let Some(path) = native_path(
                    app.dialog()
                        .file()
                        .set_title("Open threat model")
                        .add_filter("YAML model", &["yaml", "yml"])
                        .blocking_pick_file(),
                )?
                else {
                    return Ok(None);
                };
                ("/workspace/host/open-file", json!({"path":path}))
            }
            HostProjectStep::CreateProject { from } => {
                if usize::from(from.source_file.is_some())
                    + usize::from(from.model_id.is_some())
                    + usize::from(from.model_text.is_some())
                    != 1
                {
                    return Err("Choose one project source.".into());
                }
                let Some(path) = native_path(
                    app.dialog()
                        .file()
                        .set_title("Choose a new project folder")
                        .blocking_pick_folder(),
                )?
                else {
                    return Ok(None);
                };
                let mut body = json!({"path":path});
                if let Some(file) = from.source_file {
                    if Path::new(&file)
                        .file_name()
                        .and_then(|value| value.to_str())
                        != Some(&file)
                        || file.contains(['/', '\\'])
                    {
                        return Err("Choose an approved example by filename.".into());
                    }
                    body["source_file"] = json!(file);
                } else if let Some(model_id) = from.model_id {
                    if !valid_model_id(&model_id) {
                        return Err("Choose an opened model.".into());
                    }
                    body["model_id"] = json!(model_id);
                } else if let Some(text) = from.model_text {
                    let staged = StagedModel::new(&text)?;
                    body["model_id"] = json!(project_call(
                        &credentials,
                        "/workspace/host/open-file",
                        json!({"path":staged.path})
                    )?);
                    staged_model = Some(staged);
                }
                if let Some(name) = from.name {
                    body["name"] = json!(name);
                }
                ("/workspace/host/create-project", body)
            }
        };
        let folder = if route != "/workspace/host/open-file" {
            body.get("path")
                .and_then(Value::as_str)
                .map(PathBuf::from)
                .and_then(|path| fs::canonicalize(path).ok())
        } else {
            None
        };
        let result = project_call(&credentials, route, body).and_then(|model| {
            if let Some(folder) = folder {
                app.state::<ProjectHostState>()
                    .remember_folder(&model, folder)?;
            }
            Ok(Some(model))
        });
        drop(staged_model);
        result
    })
    .await
    .map_err(|_| "The project operation did not finish.".to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn proof_requires_the_session_key_and_current_challenge() {
        let key = "test-only-host-key-not-a-production-credential";
        let challenge = "a".repeat(64);
        let mut mac = Hmac::<Sha256>::new_from_slice(key.as_bytes()).unwrap();
        mac.update(PROOF_DOMAIN);
        mac.update(challenge.as_bytes());
        let proof: String = mac
            .finalize()
            .into_bytes()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect();
        let answer = json!({"challenge":challenge,"proof":proof});
        // Shared with Python's test_host_reviews.py; catches a wire mismatch.
        assert_eq!(
            answer["proof"],
            "a5098e6f9bfc3cd5b4fe96e5c06c812417af83a49fa8284384be1cda95fa7acc"
        );
        assert!(verify_proof(key, &challenge, &answer));
        assert!(!verify_proof("different-key", &challenge, &answer));
        assert!(!verify_proof(key, &"b".repeat(64), &answer));
        assert!(!verify_proof(
            key,
            &challenge,
            &json!({"engine":"tmodel-engine"})
        ));
    }

    #[test]
    fn reviewer_identity_is_private_stable_and_does_not_follow_symlinks() {
        use std::os::unix::fs::{symlink, PermissionsExt};
        let directory =
            std::env::temp_dir().join(format!("tmodel-review-{}", random_hex(16).unwrap()));
        let identity = reviewer_identity(&directory).unwrap();
        assert_eq!(reviewer_identity(&directory).unwrap(), identity);
        assert!(identity.starts_with("party:local:"));
        let path = directory.join("reviewer-id");
        assert_eq!(
            fs::metadata(&path).unwrap().permissions().mode() & 0o777,
            0o600
        );
        fs::set_permissions(&path, fs::Permissions::from_mode(0o644)).unwrap();
        assert!(reviewer_identity(&directory).is_err());
        fs::rename(&path, directory.join("original")).unwrap();
        symlink(directory.join("original"), &path).unwrap();
        assert!(reviewer_identity(&directory).is_err());
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn an_unverified_port_receives_no_bearer_token() {
        use std::net::TcpListener;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let reader = std::thread::spawn(move || {
            let (mut socket, _) = listener.accept().unwrap();
            let mut bytes = [0; 2048];
            let size = socket.read(&mut bytes).unwrap();
            let request = String::from_utf8_lossy(&bytes[..size]).into_owned();
            assert!(request.starts_with("GET /host/health?challenge="));
            assert!(!request.contains("Authorization"));
            assert!(!request.contains("test-only"));
            socket
                .write_all(b"HTTP/1.0 200 OK\r\n\r\n{\"engine\":\"tmodel-engine\"}")
                .unwrap();
        });
        assert!(verify_engine(
            port,
            &HostCredentials {
                token: "test-only-token".into(),
                identity: "test-only-identity".into(),
            }
        )
        .is_err());
        reader.join().unwrap();
    }

    fn read_headers(reader: &mut impl BufRead) -> String {
        let mut headers = String::new();
        while !headers.ends_with("\r\n\r\n") {
            assert_ne!(reader.read_line(&mut headers).unwrap(), 0);
        }
        headers
    }

    fn reply_to_import_probe(reader: &mut BufReader<TcpStream>, token: &str, keep_alive: bool) {
        let headers = read_headers(reader);
        assert!(headers.starts_with("GET /host/health?challenge="));
        assert!(headers.contains("X-Tmodel-Import: 1\r\n"));
        assert!(!headers.contains("Authorization"));
        let challenge = headers.split(['=', ' ']).nth(2).unwrap();
        let mut mac = Hmac::<Sha256>::new_from_slice(token.as_bytes()).unwrap();
        mac.update(PROOF_DOMAIN);
        mac.update(challenge.as_bytes());
        let proof = mac.finalize().into_bytes();
        let body = json!({"challenge": challenge, "proof": format!("{proof:x}")}).to_string();
        let connection = if keep_alive { "keep-alive" } else { "close" };
        write!(
            reader.get_mut(),
            "HTTP/1.0 200 OK\r\nConnection: {connection}\r\nContent-Length: {}\r\n\r\n{body}",
            body.len()
        )
        .unwrap();
    }

    #[test]
    fn an_independent_engine_receives_zero_import_bytes() {
        use std::net::TcpListener;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (socket, _) = listener.accept().unwrap();
            socket
                .set_read_timeout(Some(Duration::from_secs(3)))
                .unwrap();
            let mut reader = BufReader::new(socket);
            let headers = read_headers(&mut reader);
            let challenge = headers.split(['=', ' ']).nth(2).unwrap();
            let body = json!({"challenge": challenge, "proof": "0".repeat(64)}).to_string();
            write!(
                reader.get_mut(),
                "HTTP/1.0 200 OK\r\nConnection: keep-alive\r\nContent-Length: {}\r\n\r\n{body}",
                body.len()
            )
            .unwrap();
            let mut remaining = Vec::new();
            assert_eq!(reader.read_to_end(&mut remaining).unwrap(), 0);
            assert!(!headers.contains("Authorization"));
            listener.set_nonblocking(true).unwrap();
            assert_eq!(
                listener.accept().unwrap_err().kind(),
                std::io::ErrorKind::WouldBlock
            );
        });
        let credentials = HostCredentials {
            token: "test-only-token".into(),
            identity: "test-only-identity".into(),
        };
        let attempt = verify_import_connection(port, &credentials).and_then(|connection| {
            send_import(
                &connection,
                port,
                json!({
                    "sbom": {"name": "sbom.json", "base64": "ewD/fw=="},
                    "scan": {"name": "scan.json", "base64": "AP8="},
                    "platform": null,
                }),
            )
        });
        assert_eq!(attempt.err().as_deref(), Some("unverified_engine"));
        server.join().unwrap();
    }

    #[test]
    fn verified_upload_uses_the_proved_socket_once_and_keeps_both_payloads_intact() {
        use std::net::TcpListener;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let token = "test-only-token";
        let request = json!({
            "sbom": {"name": "sbom.json", "base64": "ewD/fw=="},
            "scan": {"name": "scan.json", "base64": "AP8="},
            "platform": "linux/arm64/v8",
        });
        let expected = request.clone();
        let server = std::thread::spawn(move || {
            let (socket, _) = listener.accept().unwrap();
            socket
                .set_read_timeout(Some(Duration::from_secs(3)))
                .unwrap();
            let mut reader = BufReader::new(socket);
            reply_to_import_probe(&mut reader, token, true);

            let headers = read_headers(&mut reader);
            assert!(headers.starts_with("POST /import/sbom HTTP/1.0\r\n"));
            assert!(!headers.contains("Authorization"));
            let length = headers
                .lines()
                .find_map(|line| line.strip_prefix("Content-Length: "))
                .unwrap()
                .parse()
                .unwrap();
            let mut bytes = vec![0; length];
            reader.read_exact(&mut bytes).unwrap();
            assert_eq!(serde_json::from_slice::<Value>(&bytes).unwrap(), expected);
            reader
                .get_mut()
                .write_all(b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\n{}")
                .unwrap();
        });
        let credentials = HostCredentials {
            token: token.into(),
            identity: "test-only-identity".into(),
        };
        let connection = verify_import_connection(port, &credentials).unwrap();
        assert_eq!(
            send_import(&connection, port, request.clone())
                .unwrap()
                .status,
            200
        );
        assert!(send_import(&connection, port, request).is_err());
        server.join().unwrap();
    }

    #[test]
    fn a_valid_proof_on_a_closing_connection_grants_no_resource() {
        use std::net::TcpListener;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let token = "test-only-token";
        let server = std::thread::spawn(move || {
            let (socket, _) = listener.accept().unwrap();
            socket
                .set_read_timeout(Some(Duration::from_secs(3)))
                .unwrap();
            let mut reader = BufReader::new(socket);
            reply_to_import_probe(&mut reader, token, false);
            assert_eq!(reader.read(&mut [0]).unwrap(), 0);
        });
        let credentials = HostCredentials {
            token: token.into(),
            identity: "test-only-identity".into(),
        };
        assert_eq!(
            verify_import_connection(port, &credentials)
                .err()
                .as_deref(),
            Some("not_enabled")
        );
        server.join().unwrap();
    }

    #[test]
    fn response_reader_checks_size_and_framing_before_accepting_json() {
        let headers = b"HTTP/1.0 200 OK\r\nContent-Length: 3\r\n\r\n";
        assert_eq!(
            read_engine_response(headers.as_slice(), headers.len() as u64 + 2).err(),
            Some(TransportError::Oversized)
        );

        for response in [
            "HTTP/1.0 200 OK\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{}",
            "HTTP/1.0 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 2\r\n\r\n{}",
            "HTTP/1.0 200 OK\r\nContent-Length: 3\r\n\r\n{}",
        ] {
            assert!(read_engine_response(response.as_bytes(), response.len() as u64 + 1).is_err());
        }
        let headers = format!(
            "HTTP/1.0 200 OK\r\nX-Test: {}\r\nContent-Length: 2\r\n\r\n{{}}",
            "a".repeat(MAX_RESPONSE_HEADERS as usize)
        );
        assert!(read_engine_response(headers.as_bytes(), headers.len() as u64).is_err());

        let valid = b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\n{}";
        let (answer, _) = read_engine_response(valid.as_slice(), valid.len() as u64).unwrap();
        assert_eq!(answer.status, 200);
        assert_eq!(answer.body, json!({}));
    }

    #[test]
    fn review_response_limit_allows_multiple_large_model_projections() {
        let size = MAX_RESPONSE as usize + 1024;
        let value = "x".repeat(size - 2);
        let header = format!("HTTP/1.0 200 OK\r\nContent-Length: {size}\r\n\r\n");
        let response = || {
            header
                .as_bytes()
                .chain(b"\"".as_slice())
                .chain(value.as_bytes())
                .chain(b"\"".as_slice())
        };
        assert_eq!(
            read_engine_response(response(), MAX_RESPONSE).err(),
            Some(TransportError::Oversized)
        );
        let (answer, _) = read_engine_response(response(), MAX_REVIEW_RESPONSE).unwrap();
        assert_eq!(answer.body.as_str().unwrap().len(), value.len());
        let too_large = format!(
            "HTTP/1.0 200 OK\r\nContent-Length: {}\r\n\r\n",
            MAX_REVIEW_RESPONSE + 1
        );
        assert_eq!(
            read_engine_response(too_large.as_bytes(), MAX_REVIEW_RESPONSE).err(),
            Some(TransportError::Oversized)
        );
    }

    #[test]
    fn dispatched_review_save_timeout_and_disconnect_stay_ambiguous() {
        use std::net::TcpListener;
        for timeout in [true, false] {
            let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
            let port = listener.local_addr().unwrap().port();
            let server = std::thread::spawn(move || {
                let (mut socket, _) = listener.accept().unwrap();
                let probe = read_test_request(&mut socket);
                socket.write_all(proof_response(&probe).as_bytes()).unwrap();
                assert!(read_test_request(&mut socket).starts_with("POST /reviews/changes "));
                if timeout {
                    // A partial header must preserve the socket's timeout classification.
                    socket
                        .write_all(b"HTTP/1.0 200 OK\r\nContent-Length: ")
                        .unwrap();
                    std::thread::sleep(Duration::from_millis(650));
                }
            });
            let failure = verified_project_answer(
                port,
                &test_credentials(),
                "/reviews/changes",
                &json!({}),
                Duration::from_millis(350),
                MAX_REVIEW_RESPONSE,
            )
            .err()
            .unwrap();
            assert!(failure.dispatched);
            assert_eq!(
                failure.code,
                if timeout {
                    TransportError::Timeout
                } else {
                    TransportError::Connection
                }
            );
            server.join().unwrap();
        }
    }

    #[test]
    fn deadline_reader_refuses_to_read_after_the_absolute_deadline() {
        use std::net::TcpListener;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let socket = TcpStream::connect(listener.local_addr().unwrap()).unwrap();
        let (mut peer, _) = listener.accept().unwrap();
        peer.write_all(b"{}").unwrap();
        let mut reader = DeadlineReader {
            socket: &socket,
            deadline: Instant::now(),
        };
        assert_eq!(
            reader.read(&mut [0; 2]).unwrap_err().kind(),
            std::io::ErrorKind::TimedOut
        );
    }

    #[test]
    fn canceling_the_resource_interrupts_a_blocked_response_read() {
        use std::net::TcpListener;
        use std::sync::mpsc;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let token = "test-only-token";
        let (received, waiting) = mpsc::channel();
        let server = std::thread::spawn(move || {
            let (socket, _) = listener.accept().unwrap();
            socket
                .set_read_timeout(Some(Duration::from_secs(3)))
                .unwrap();
            let mut reader = BufReader::new(socket);
            reply_to_import_probe(&mut reader, token, true);
            assert!(read_headers(&mut reader).starts_with("POST /import/sbom "));
            let mut body = [0; 2];
            reader.read_exact(&mut body).unwrap();
            assert_eq!(&body, b"{}");
            received.send(()).unwrap();
            assert_eq!(reader.read(&mut [0]).unwrap(), 0);
        });
        let credentials = HostCredentials {
            token: token.into(),
            identity: "test-only-identity".into(),
        };
        let connection = Arc::new(verify_import_connection(port, &credentials).unwrap());
        let worker = Arc::clone(&connection);
        let in_flight = std::thread::spawn(move || send_import(&worker, port, json!({})));
        waiting.recv_timeout(Duration::from_secs(3)).unwrap();
        Resource::close(connection);
        assert!(in_flight.join().unwrap().is_err());
        server.join().unwrap();
    }

    #[test]
    fn read_only_engine_declines_a_session_without_startup_retries() {
        use std::net::TcpListener;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (mut socket, _) = listener.accept().unwrap();
            let mut bytes = [0; 2048];
            assert!(socket.read(&mut bytes).unwrap() > 0);
            socket.write_all(b"HTTP/1.0 503 Service Unavailable\r\n\r\n{\"error\":{\"code\":\"workspace_failure\"}}").unwrap();
        });
        assert!(!verify_engine(
            port,
            &HostCredentials {
                token: "test-only-token".into(),
                identity: "test-only-identity".into(),
            }
        )
        .unwrap());
        server.join().unwrap();
    }

    #[test]
    fn webview_cannot_supply_paths_or_reviewer_identities() {
        assert!(serde_json::from_value::<HostProjectStep>(
            json!({"kind":"open-file","path":"/tmp/unchecked.yaml"})
        )
        .is_err());
        assert!(serde_json::from_value::<HostProjectStep>(json!({"kind":"create-project","from":{"source_file":"example.yaml","reviewer_id":"sponsor"}})).is_err());
        assert!(valid_model_id(&format!("project:{}", "a".repeat(32))));
        assert!(!valid_model_id("../../unopened.yaml"));
    }
    fn test_credentials() -> HostCredentials {
        HostCredentials {
            token: "test-only-token".into(),
            identity: "test-only-identity".into(),
        }
    }

    fn read_test_request(socket: &mut TcpStream) -> String {
        socket
            .set_read_timeout(Some(Duration::from_secs(3)))
            .unwrap();
        let mut bytes = Vec::new();
        while !bytes.ends_with(b"\r\n\r\n") {
            let mut byte = [0];
            socket.read_exact(&mut byte).unwrap();
            bytes.push(byte[0]);
            assert!(bytes.len() < 8192);
        }
        let headers = String::from_utf8(bytes.clone()).unwrap();
        if let Some(length) = headers
            .lines()
            .find_map(|line| line.strip_prefix("Content-Length: "))
        {
            let mut body = vec![0; length.trim().parse::<usize>().unwrap()];
            socket.read_exact(&mut body).unwrap();
            bytes.extend(body);
        }
        String::from_utf8(bytes).unwrap()
    }

    fn proof_response(request: &str) -> String {
        let challenge = request
            .split("challenge=")
            .nth(1)
            .unwrap()
            .split(' ')
            .next()
            .unwrap();
        assert!(!request.contains("Authorization"));
        assert!(!request.contains("test-only-token"));
        assert!(!request.contains("/private/source.yaml"));
        assert!(request.contains("X-Tmodel-Project: 1"));
        let mut mac = Hmac::<Sha256>::new_from_slice(test_credentials().token.as_bytes()).unwrap();
        mac.update(PROOF_DOMAIN);
        mac.update(challenge.as_bytes());
        let proof: String = mac
            .finalize()
            .into_bytes()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect();
        let body = json!({"challenge":challenge,"proof":proof}).to_string();
        format!(
            "HTTP/1.0 200 OK\r\nConnection: keep-alive\r\nContent-Length: {}\r\n\r\n{body}",
            body.len()
        )
    }

    #[test]
    fn project_read_cancellation_closes_only_its_own_socket() {
        use std::net::TcpListener;
        use std::sync::mpsc;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let (received, waiting) = mpsc::channel();
        let server = std::thread::spawn(move || {
            let (mut first, _) = listener.accept().unwrap();
            let probe = read_test_request(&mut first);
            first.write_all(proof_response(&probe).as_bytes()).unwrap();
            assert!(read_test_request(&mut first).starts_with("GET /workspace/models "));
            received.send(()).unwrap();

            let (mut second, _) = listener.accept().unwrap();
            let probe = read_test_request(&mut second);
            second.write_all(proof_response(&probe).as_bytes()).unwrap();
            assert_eq!(first.read(&mut [0]).unwrap(), 0);
            let refresh = read_test_request(&mut second);
            assert!(refresh.starts_with("POST /reviews/refresh "));
            assert!(refresh.contains("Authorization: Bearer test-only-token\r\n"));
            second
                .write_all(b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\n{}")
                .unwrap();
        });
        let open = |operation| {
            let credentials = test_credentials();
            let deadline = Instant::now() + Duration::from_secs(3);
            let socket = open_verified_connection(port, &credentials, "Project", deadline).unwrap();
            Arc::new(ProjectReadConnection {
                socket,
                credentials,
                operation,
                deadline,
            })
        };
        let first = open(ProjectReadOperation::Models);
        let worker = Arc::clone(&first);
        let stalled = std::thread::spawn(move || worker.read(port, &json!({})));
        waiting.recv_timeout(Duration::from_secs(3)).unwrap();
        let second = open(ProjectReadOperation::Refresh);
        Resource::close(first);
        assert_eq!(
            stalled.join().unwrap().err().unwrap().code,
            TransportError::Cancelled
        );
        assert_eq!(second.read(port, &json!({})).unwrap().status, 200);
        assert!(second.read(port, &json!({})).is_err());
        server.join().unwrap();
    }

    #[test]
    fn native_project_grant_uses_the_socket_that_proved_its_session() {
        use std::net::TcpListener;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (mut socket, _) = listener.accept().unwrap();
            let probe = read_test_request(&mut socket);
            socket.write_all(proof_response(&probe).as_bytes()).unwrap();
            let request = read_test_request(&mut socket);
            assert!(request.starts_with("POST /workspace/host/open-file "));
            assert!(request.contains("Authorization: Bearer test-only-token\r\n"));
            assert!(request.ends_with(r#"{"path":"/private/source.yaml"}"#));
            socket
                .write_all(b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\n{}")
                .unwrap();
        });
        assert_eq!(
            verified_project_request(
                port,
                &test_credentials(),
                "/workspace/host/open-file",
                &json!({"path":"/private/source.yaml"})
            )
            .unwrap(),
            json!({})
        );
        server.join().unwrap();
    }

    #[test]
    fn native_project_grant_refuses_invalid_proof_or_ambiguous_framing_without_secrets() {
        use std::net::TcpListener;
        for case in [
            "bad-proof",
            "closed",
            "duplicate-length",
            "transfer-encoding",
        ] {
            let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
            let port = listener.local_addr().unwrap().port();
            let server = std::thread::spawn(move || {
                let (mut socket, _) = listener.accept().unwrap();
                let probe = read_test_request(&mut socket);
                let valid = proof_response(&probe);
                let response = match case {
                    "bad-proof" => {
                        let (headers, body) = valid.split_once("\r\n\r\n").unwrap();
                        let mut answer: Value = serde_json::from_str(body).unwrap();
                        answer["proof"] = json!("0".repeat(64));
                        format!("{headers}\r\n\r\n{answer}")
                    }
                    "closed" => valid.replace("keep-alive", "close"),
                    "duplicate-length" => {
                        valid.replace("Connection:", "Content-Length: 0\r\nConnection:")
                    }
                    _ => valid.replace("Connection:", "Transfer-Encoding: chunked\r\nConnection:"),
                };
                socket.write_all(response.as_bytes()).unwrap();
                let mut rest = Vec::new();
                // A framing rejection may close the socket with unread response bytes.
                let _ = socket.read_to_end(&mut rest);
                assert!(rest.is_empty(), "secrets sent before verification: {case}");
            });
            assert!(verified_project_request(
                port,
                &test_credentials(),
                "/workspace/host/open-file",
                &json!({"path":"/private/source.yaml"})
            )
            .is_err());
            server.join().unwrap();
        }
    }

    #[test]
    fn lost_verified_project_connection_is_never_replaced() {
        use std::net::TcpListener;
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (mut socket, _) = listener.accept().unwrap();
            let probe = read_test_request(&mut socket);
            socket.write_all(proof_response(&probe).as_bytes()).unwrap();
            // The proven peer disappears before answering the privileged operation.
            drop(socket);
            listener.set_nonblocking(true).unwrap();
            let deadline = Instant::now() + Duration::from_millis(300);
            while Instant::now() < deadline {
                assert!(listener.accept().is_err(), "must not reconnect after proof");
                std::thread::sleep(Duration::from_millis(5));
            }
        });
        assert!(verified_project_request(
            port,
            &test_credentials(),
            "/workspace/host/open-file",
            &json!({"path":"/private/source.yaml"})
        )
        .is_err());
        server.join().unwrap();
    }

    #[test]
    fn imported_yaml_staging_is_private_separate_and_cleaned_on_return() {
        use std::os::unix::fs::PermissionsExt;
        let project =
            std::env::temp_dir().join(format!("tmodel-project-{}", random_hex(16).unwrap()));
        fs::create_dir(&project).unwrap();
        let text = "# original bytes\ncomponents: []\n";
        let (source, directory);
        {
            let staged = StagedModel::new(text).unwrap();
            source = staged.path.clone();
            directory = staged.directory.clone();
            assert!(!source.starts_with(&project));
            assert_eq!(fs::read_dir(&project).unwrap().count(), 0);
            assert_eq!(fs::read_to_string(&source).unwrap(), text);
            assert_eq!(
                fs::metadata(&directory).unwrap().permissions().mode() & 0o777,
                0o700
            );
            assert_eq!(
                fs::metadata(&source).unwrap().permissions().mode() & 0o777,
                0o600
            );
            // A project-creation failure takes the same Drop path as success.
        }
        assert!(!source.exists() && !directory.exists());
        assert!(project.is_dir());
        assert!(StagedModel::new(" ").is_err());
        fs::remove_dir(project).unwrap();
    }
}
