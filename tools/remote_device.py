"""
Remote Device Tool for Jarvis
Allows Jarvis to discover and control remote devices running the Jarvis agent.
"""

from .registry import tool
from typing import Dict, List, Any, Optional
import asyncio
import json
import websockets
import logging

logger = logging.getLogger(__name__)

# Global connection pool for remote devices
_remote_connections: Dict[str, websockets.WebSocketClientProtocol] = {}
_pending_requests: Dict[str, asyncio.Future] = {}
_request_counter = 0


async def _get_connection(device_id: str, server_url: str = "ws://192.168.178.79:9091") -> websockets.WebSocketClientProtocol:
    """Get or create WebSocket connection to remote device via Jarvis server."""
    if device_id in _remote_connections:
        ws = _remote_connections[device_id]
        # Check connection state properly (websockets 17.x uses state property)
        is_open = False
        try:
            is_open = ws.state.name == "OPEN" if hasattr(ws, 'state') else False
        except:
            is_open = False
        if is_open:
            return ws
    
    # Connect via Jarvis server which proxies to device
    ws = await websockets.connect(f"{server_url}/device/{device_id}")
    _remote_connections[device_id] = ws
    return ws


def _next_request_id() -> str:
    global _request_counter
    _request_counter += 1
    return f"req_{_request_counter}"


async def _send_and_wait(ws: websockets.WebSocketClientProtocol, action: str, params: dict, timeout: float = 30) -> dict:
    """Send action to remote device and wait for result."""
    request_id = _next_request_id()
    
    message = {
        "type": "execute",
        "payload": {
            "action": action,
            "params": params
        },
        "request_id": request_id
    }
    
    future = asyncio.get_event_loop().create_future()
    _pending_requests[request_id] = future
    
    try:
        await ws.send(json.dumps(message))
        result = await asyncio.wait_for(future, timeout=timeout)
        return result
    except asyncio.TimeoutError:
        raise TimeoutError(f"Device request timed out after {timeout}s")
    finally:
        _pending_requests.pop(request_id, None)


# --- Tool definitions ---

@tool(
    name="remote_device_list",
    description="Elenca tutti i dispositivi remoti connessi a Jarvis.",
    parameters={
        "type": "object",
        "properties": {},
        "required": []
    }
)
async def remote_device_list() -> List[dict]:
    """Lista tutti i dispositivi remoti registrati."""
    # This would query the Jarvis server for registered devices
    # For now, return mock structure
    return {
        "devices": [],
        "message": "Use remote_device_discover to scan for devices"
    }


@tool(
    name="remote_device_discover",
    description="Scansiona la rete per dispositivi Jarvis agent connessi.",
    parameters={
        "type": "object",
        "properties": {
            "timeout": {"type": "integer", "description": "Timeout in secondi (default 10)", "default": 10}
        },
        "required": []
    }
)
async def remote_device_discover(timeout: int = 10) -> dict:
    """Scansiona per dispositivi agent connessi."""
    try:
        # Connect to Jarvis server to get device list
        ws = await websockets.connect("ws://192.168.178.79:9091/devices")
        await ws.send(json.dumps({"type": "list_devices"}))
        response = await asyncio.wait_for(ws.recv(), timeout=timeout)
        await ws.close()
        return json.loads(response)
    except Exception as e:
        logger.error(f"Discovery failed: {e}")
        return {"error": str(e), "devices": []}


@tool(
    name="remote_shell",
    description="Esegue un comando shell su un dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "command": {"type": "string", "description": "Comando da eseguire"},
            "timeout": {"type": "integer", "description": "Timeout in secondi (default 30)", "default": 30},
            "cwd": {"type": "string", "description": "Directory di lavoro", "default": "~"}
        },
        "required": ["device_id", "command"]
    }
)
async def remote_shell(device_id: str, command: str, timeout: int = 30, cwd: str = "~") -> dict:
    """Esegue comando shell su dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "shell", {"command": command, "timeout": timeout, "cwd": cwd})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_read_file",
    description="Legge un file da un dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "path": {"type": "string", "description": "Percorso del file"}
        },
        "required": ["device_id", "path"]
    }
)
async def remote_read_file(device_id: str, path: str) -> dict:
    """Legge file da dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "read_file", {"path": path})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_write_file",
    description="Scrive un file su un dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "path": {"type": "string", "description": "Percorso del file"},
            "content": {"type": "string", "description": "Contenuto da scrivere"}
        },
        "required": ["device_id", "path", "content"]
    }
)
async def remote_write_file(device_id: str, path: str, content: str) -> dict:
    """Scrive file su dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "write_file", {"path": path, "content": content})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_list_dir",
    description="Elenca contenuto directory su dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "path": {"type": "string", "description": "Percorso directory", "default": "~"}
        },
        "required": ["device_id"]
    }
)
async def remote_list_dir(device_id: str, path: str = "~") -> dict:
    """Elenca directory su dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "list_dir", {"path": path})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_notify",
    description="Invia notifica su dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "title": {"type": "string", "description": "Titolo notifica", "default": "Jarvis"},
            "message": {"type": "string", "description": "Testo notifica"},
            "urgency": {"type": "string", "description": "Urgenza (low/normal/critical)", "default": "normal"}
        },
        "required": ["device_id", "message"]
    }
)
async def remote_notify(device_id: str, message: str, title: str = "Jarvis", urgency: str = "normal") -> dict:
    """Invia notifica su dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "notify", {"title": title, "message": message, "urgency": urgency})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_open_app",
    description="Apre un'applicazione su dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "app": {"type": "string", "description": "Nome applicazione"},
            "args": {"type": "array", "items": {"type": "string"}, "description": "Argomenti aggiuntivi"}
        },
        "required": ["device_id", "app"]
    }
)
async def remote_open_app(device_id: str, app: str, args: list = None) -> dict:
    """Apre app su dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "open_app", {"app": app, "args": args or []})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_open_url",
    description="Apre un URL nel browser predefinito del dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "url": {"type": "string", "description": "URL da aprire"}
        },
        "required": ["device_id", "url"]
    }
)
async def remote_open_url(device_id: str, url: str) -> dict:
    """Apre URL su dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "open_url", {"url": url})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_get_clipboard",
    description="Ottiene contenuto clipboard da dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"}
        },
        "required": ["device_id"]
    }
)
async def remote_get_clipboard(device_id: str) -> dict:
    """Ottiene clipboard da dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "get_clipboard", {})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_set_clipboard",
    description="Imposta clipboard su dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "text": {"type": "string", "description": "Testo da mettere in clipboard"}
        },
        "required": ["device_id", "text"]
    }
)
async def remote_set_clipboard(device_id: str, text: str) -> dict:
    """Imposta clipboard su dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "set_clipboard", {"text": text})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_system_info",
    description="Ottiene informazioni sistema da dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"}
        },
        "required": ["device_id"]
    }
)
async def remote_system_info(device_id: str) -> dict:
    """Ottiene info sistema da dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "get_system_info", {})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_adb",
    description="Esegue comando ADB su dispositivo remoto (richiede ADB installato sul dispositivo).",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "command": {"type": "string", "description": "Comando ADB (default: devices)", "default": "devices"}
        },
        "required": ["device_id"]
    }
)
async def remote_adb(device_id: str, command: str = "devices") -> dict:
    """Esegue comando ADB su dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "adb", {"command": command})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


@tool(
    name="remote_kdeconnect",
    description="Esegue comando KDE Connect su dispositivo remoto.",
    parameters={
        "type": "object",
        "properties": {
            "device_id": {"type": "string", "description": "ID del dispositivo target"},
            "command": {"type": "string", "description": "Comando KDE Connect", "default": "--list-devices"}
        },
        "required": ["device_id"]
    }
)
async def remote_kdeconnect(device_id: str, command: str = "--list-devices") -> dict:
    """Esegue comando KDE Connect su dispositivo remoto."""
    try:
        ws = await _get_connection(device_id)
        result = await _send_and_wait(ws, "kdeconnect", {"command": command})
        return result
    except Exception as e:
        return {"error": str(e), "success": False}
