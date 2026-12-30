"""
Filesystem Tools for JARVIS Function Calling
Tool sandboxati per lettura/scrittura file, basati su registry.py.
Accesso a percorsi multipli consentiti, esclusi file di sistema.
"""

import os
import shutil
import time
from .registry import tool

# Radici consentite per l'accesso filesystem
ALLOWED_ROOTS = [
    os.path.realpath(os.path.expanduser("/srv/dati")),   # Dati Jarvis, Honcho, freellmapi
    os.path.realpath(os.path.expanduser("/mnt")),        # Mount esterni (HDD, NAS, ecc.)
    os.path.realpath(os.path.expanduser("/home/marco")), # Home utente
    os.path.realpath(os.path.expanduser("/tmp")),        # File temporanei
]

# Pattern bloccati (file sensibili)
BLOCKED_PATTERNS = [
    ".ssh", ".gnupg", "credentials", ".env", "id_rsa",
    "id_ed25519", "id_dsa", "authorized_keys", "known_hosts",
    "passwd", "shadow", "sudoers", "private_key", "secret",
    "api_key", "token", "password", "passwd", "bak", "backup",
]

# Percorsi di sistema sempre bloccati (anche se dentro allowed roots per errore)
SYSTEM_BLOCKED_PREFIXES = [
    "/etc/", "/bin/", "/sbin/", "/sys/", "/proc/", "/boot/",
    "/root/", "/var/lib/docker/", "/var/lib/kubelet/",
    "/usr/bin/", "/usr/sbin/", "/lib/", "/lib64/",
]


class FilesystemAccessError(PermissionError):
    """Sollevato quando un path richiesto esce dalla sandbox o è bloccato."""
    pass


def is_path_allowed(candidate: str) -> bool:
    """Verifica se il percorso reale è dentro una delle radici consentite."""
    real_candidate = os.path.realpath(candidate)
    
    # Controlla se è dentro una radice consentita
    allowed = False
    for root in ALLOWED_ROOTS:
        root_real = os.path.realpath(root)
        if real_candidate == root_real or real_candidate.startswith(root_real + os.sep):
            allowed = True
            break
    
    if not allowed:
        return False
    
    # Blocca percorsi di sistema anche se per errore dentro allowed roots
    for prefix in SYSTEM_BLOCKED_PREFIXES:
        if real_candidate.startswith(os.path.realpath(prefix)):
            return False
    
    return True


def is_path_blocked(candidate: str) -> bool:
    """Verifica se il percorso contiene pattern bloccati."""
    lowered = candidate.lower()
    for pattern in BLOCKED_PATTERNS:
        if pattern in lowered:
            return True
    return False


def safe_path(user_path: str) -> str:
    """
    Converte un path utente (relativo o assoluto) in path reale validato.
    
    Accetta sia percorsi relativi (rispetto alla prima radice consentita)
    che percorsi assoluti, purché dentro ALLOWED_ROOTS.
    """
    # Se path assoluto, usalo direttamente
    if os.path.isabs(user_path):
        candidate = os.path.realpath(user_path)
    else:
        # Relativo alla prima radice consentita
        base_root = ALLOWED_ROOTS[0]
        candidate = os.path.realpath(os.path.join(base_root, user_path))
    
    if not is_path_allowed(candidate):
        allowed_str = ", ".join(ALLOWED_ROOTS)
        raise FilesystemAccessError(
            f"Path fuori dalle directory consentite ({allowed_str}): {user_path}"
        )
    
    if is_path_blocked(candidate):
        raise FilesystemAccessError(f"Percorso riservato, accesso negato: {user_path}")
    
    return candidate


@tool(
    name="read_file",
    description="Legge il contenuto completo di un file di testo dentro la cartella del progetto JARVIS.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Percorso relativo alla root del progetto (es. 'notes/todo.txt')"}
        },
        "required": ["path"]
    }
)
def read_file(path: str) -> str:
    full = safe_path(path)
    if not os.path.isfile(full):
        raise FileNotFoundError(f"File non trovato: {path}")
    with open(full, "r", encoding="utf-8") as f:
        return f.read()


@tool(
    name="list_directory",
    description="Elenca file e sottocartelle di una directory dentro il progetto JARVIS.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Percorso relativo della cartella da elencare (vuoto = root del progetto)"}
        },
        "required": []
    }
)
def list_directory(path: str = ".") -> list:
    full = safe_path(path)
    if not os.path.isdir(full):
        raise NotADirectoryError(f"Non è una cartella: {path}")
    entries = []
    for name in sorted(os.listdir(full)):
        entry_path = os.path.join(full, name)
        entries.append({
            "name": name,
            "type": "dir" if os.path.isdir(entry_path) else "file",
        })
    return entries


@tool(
    name="get_file_info",
    description="Restituisce metadati (dimensione, data modifica) di un file o cartella.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Percorso relativo del file o cartella"}
        },
        "required": ["path"]
    }
)
def get_file_info(path: str) -> dict:
    full = safe_path(path)
    if not os.path.exists(full):
        raise FileNotFoundError(f"Percorso non trovato: {path}")
    stat = os.stat(full)
    return {
        "size_bytes": stat.st_size,
        "modified": stat.st_mtime,
        "is_directory": os.path.isdir(full),
    }


@tool(
    name="write_file",
    description="Crea un nuovo file o sovrascrive uno esistente dentro il progetto JARVIS. Richiede conferma.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Percorso relativo del file da scrivere"},
            "content": {"type": "string", "description": "Contenuto testuale da scrivere nel file"}
        },
        "required": ["path", "content"]
    },
    requires_approval=True
)
def write_file(path: str, content: str) -> str:
    full = safe_path(path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)
    return f"File scritto: {path} ({len(content)} caratteri)"


@tool(
    name="create_directory",
    description="Crea una nuova cartella (e le eventuali cartelle padre mancanti) dentro il progetto JARVIS.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Percorso relativo della cartella da creare"}
        },
        "required": ["path"]
    },
    requires_approval=True
)
def create_directory(path: str) -> str:
    full = safe_path(path)
    os.makedirs(full, exist_ok=True)
    return f"Cartella creata: {path}"


@tool(
    name="move_file",
    description="Sposta o rinomina un file/cartella dentro il progetto JARVIS.",
    parameters={
        "type": "object",
        "properties": {
            "source": {"type": "string", "description": "Percorso relativo attuale del file/cartella"},
            "destination": {"type": "string", "description": "Nuovo percorso relativo di destinazione"}
        },
        "required": ["source", "destination"]
    },
    requires_approval=True
)
def move_file(source: str, destination: str) -> str:
    src_full = safe_path(source)
    dst_full = safe_path(destination)

    if not os.path.exists(src_full):
        raise FileNotFoundError(f"Sorgente non trovata: {source}")
    if os.path.exists(dst_full):
        raise FileExistsError(f"Destinazione già esistente: {destination}")

    os.makedirs(os.path.dirname(dst_full), exist_ok=True)
    shutil.move(src_full, dst_full)
    return f"Spostato: {source} -> {destination}"


@tool(
    name="delete_file",
    description="Sposta un file o una cartella nel cestino del progetto JARVIS (non cancella mai definitivamente).",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Percorso relativo del file o cartella da eliminare"}
        },
        "required": ["path"]
    },
    requires_approval=True
)
def delete_file(path: str) -> str:
    full = safe_path(path)

    if not os.path.exists(full):
        raise FileNotFoundError(f"Percorso non trovato: {path}")

    trash_dir = os.path.join(ALLOWED_ROOT, ".trash")
    os.makedirs(trash_dir, exist_ok=True)

    name = os.path.basename(full)
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    trash_path = os.path.join(trash_dir, f"{timestamp}_{name}")

    shutil.move(full, trash_path)
    return f"Spostato nel cestino: {path} -> .trash/{timestamp}_{name}"
