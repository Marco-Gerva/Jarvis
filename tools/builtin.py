"""
Builtin Tools for JARVIS
Core system tools available to the LLM.
"""

import os
import subprocess
import json
import psutil
from datetime import datetime
from typing import Dict, Any, List, Optional
from pathlib import Path

from .registry import tool, get_registry


@tool(
    name="get_current_time",
    description="Get current date and time in ISO format",
    parameters={"type": "object", "properties": {}, "required": []}
)
def get_current_time() -> str:
    """Get current date and time."""
    return datetime.now().isoformat()


@tool(
    name="get_system_stats",
    description="Get system statistics (CPU, RAM, Disk, Network)",
    parameters={"type": "object", "properties": {}, "required": []}
)
def get_system_stats() -> Dict[str, Any]:
    """Get current system statistics."""
    try:
        cpu_pct = psutil.cpu_percent(interval=0.1)
        cpu_cores = psutil.cpu_count(logical=True)

        ram = psutil.virtual_memory()
        ram_pct = ram.percent
        ram_used_gb = ram.used / (1024**3)
        ram_total_gb = ram.total / (1024**3)

        disk = psutil.disk_usage('/')
        disk_pct = disk.percent
        disk_used_gb = disk.used / (1024**3)
        disk_total_gb = disk.total / (1024**3)

        net = psutil.net_io_counters()
        net_sent_mb = net.bytes_sent / (1024**2)
        net_recv_mb = net.bytes_recv / (1024**2)

        return {
            "cpu": {"usage_percent": cpu_pct, "cores": cpu_cores},
            "ram": {"usage_percent": ram_pct, "used_gb": round(ram_used_gb, 1), "total_gb": round(ram_total_gb, 1)},
            "disk": {"usage_percent": disk_pct, "used_gb": round(disk_used_gb, 1), "total_gb": round(disk_total_gb, 1)},
            "network": {"sent_mb": round(net_sent_mb, 1), "received_mb": round(net_recv_mb, 1)}
        }
    except Exception as e:
        return {"error": str(e)}


@tool(
    name="run_shell_command",
    description="Execute a shell command and return output. Use for system operations.",
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "Shell command to execute"},
            "cwd": {"type": "string", "description": "Working directory (optional)", "default": "/Users/Marco"},
            "timeout": {"type": "integer", "description": "Timeout in seconds (default 30)", "default": 30}
        },
        "required": ["command"]
    },
    requires_approval=True
)
def run_shell_command(command: str, cwd: str = "/Users/Marco", timeout: int = 30) -> Dict[str, Any]:
    """Execute a shell command and return stdout/stderr/exit_code."""
    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout
        )
        return {
            "exit_code": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr
        }
    except subprocess.TimeoutExpired:
        return {"error": f"Command timed out after {timeout}s"}
    except Exception as e:
        return {"error": str(e)}


@tool(
    name="read_file",
    description="Read contents of a file. Use to examine file contents, code, configs, logs, etc.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute path to the file to read"},
            "max_lines": {"type": "integer", "description": "Maximum number of lines to read (default 500, use -1 for all)", "default": 500},
            "encoding": {"type": "string", "description": "File encoding (default utf-8)", "default": "utf-8"}
        },
        "required": ["path"]
    },
    requires_approval=False
)
def read_file(path: str, max_lines: int = 500, encoding: str = "utf-8") -> Dict[str, Any]:
    """Read contents of a file with safety limits."""
    try:
        # Security: only allow reading within user's home directory
        path_obj = Path(path).expanduser().resolve()
        home = Path.home().resolve()

        # Check if path is within home directory
        try:
            path_obj.relative_to(home)
        except ValueError:
            return {"error": f"Access denied: path must be within home directory ({home})"}

        if not path_obj.exists():
            return {"error": f"File not found: {path}"}

        if not path_obj.is_file():
            return {"error": f"Not a file: {path}"}

        # Check file size (max 10MB)
        file_size = path_obj.stat().st_size
        if file_size > 10 * 1024 * 1024:
            return {"error": f"File too large: {file_size / (1024*1024):.1f}MB (max 10MB)"}

        with open(path_obj, 'r', encoding=encoding) as f:
            if max_lines == -1:
                content = f.read()
            else:
                lines = f.readlines()
                content = ''.join(lines[:max_lines])
                if len(lines) > max_lines:
                    content += f"\n... (truncated, {len(lines)} total lines, showing first {max_lines})"

        return {
            "path": str(path_obj),
            "size_bytes": file_size,
            "lines": len(content.splitlines()) if content else 0,
            "content": content
        }
    except UnicodeDecodeError:
        return {"error": f"Cannot decode file as {encoding}. Try binary mode or different encoding."}
    except Exception as e:
        return {"error": str(e)}


@tool(
    name="list_directory",
    description="List contents of a directory. Use to explore filesystem structure.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute path to the directory to list"},
            "show_hidden": {"type": "boolean", "description": "Show hidden files (default false)", "default": False}
        },
        "required": ["path"]
    },
    requires_approval=False
)
def list_directory(path: str, show_hidden: bool = False) -> Dict[str, Any]:
    """List contents of a directory."""
    try:
        path_obj = Path(path).expanduser().resolve()
        home = Path.home().resolve()

        try:
            path_obj.relative_to(home)
        except ValueError:
            return {"error": f"Access denied: path must be within home directory ({home})"}

        if not path_obj.exists():
            return {"error": f"Directory not found: {path}"}

        if not path_obj.is_dir():
            return {"error": f"Not a directory: {path}"}

        items = []
        for item in sorted(path_obj.iterdir()):
            if not show_hidden and item.name.startswith('.'):
                continue

            stat = item.stat()
            items.append({
                "name": item.name,
                "type": "directory" if item.is_dir() else "file",
                "size_bytes": stat.st_size if item.is_file() else None,
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()
            })

        return {
            "path": str(path_obj),
            "total_items": len(items),
            "items": items
        }
    except Exception as e:
        return {"error": str(e)}


@tool(
    name="write_file",
    description="Create or overwrite a file with given content. Use to create new files or replace existing ones.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute path to the file to write"},
            "content": {"type": "string", "description": "Content to write to the file"},
            "encoding": {"type": "string", "description": "File encoding (default utf-8)", "default": "utf-8"},
            "create_dirs": {"type": "boolean", "description": "Create parent directories if they don't exist (default true)", "default": True}
        },
        "required": ["path", "content"]
    },
    requires_approval=True
)
def write_file(path: str, content: str, encoding: str = "utf-8", create_dirs: bool = True) -> Dict[str, Any]:
    """Write content to a file, creating directories if needed."""
    try:
        path_obj = Path(path).expanduser().resolve()
        home = Path.home().resolve()

        # Security: only allow writing within home directory
        try:
            path_obj.relative_to(home)
        except ValueError:
            return {"error": f"Access denied: path must be within home directory ({home})"}

        # Create parent directories if needed
        if create_dirs:
            path_obj.parent.mkdir(parents=True, exist_ok=True)

        # Write file
        with open(path_obj, 'w', encoding=encoding) as f:
            f.write(content)

        file_size = path_obj.stat().st_size
        return {
            "path": str(path_obj),
            "size_bytes": file_size,
            "lines": len(content.splitlines()),
            "status": "created" if not path_obj.exists() else "overwritten"
        }
    except Exception as e:
        return {"error": str(e)}


@tool(
    name="edit_file",
    description="Edit a file by replacing specific text. Use for targeted modifications without rewriting entire file.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute path to the file to edit"},
            "old_text": {"type": "string", "description": "Exact text to find and replace (must be unique)"},
            "new_text": {"type": "string", "description": "Text to replace with"},
            "encoding": {"type": "string", "description": "File encoding (default utf-8)", "default": "utf-8"}
        },
        "required": ["path", "old_text", "new_text"]
    },
    requires_approval=True
)
def edit_file(path: str, old_text: str, new_text: str, encoding: str = "utf-8") -> Dict[str, Any]:
    """Edit a file by replacing specific text with new text."""
    try:
        path_obj = Path(path).expanduser().resolve()
        home = Path.home().resolve()

        # Security: only allow editing within home directory
        try:
            path_obj.relative_to(home)
        except ValueError:
            return {"error": f"Access denied: path must be within home directory ({home})"}

        if not path_obj.exists():
            return {"error": f"File not found: {path}"}

        if not path_obj.is_file():
            return {"error": f"Not a file: {path}"}

        # Read current content
        with open(path_obj, 'r', encoding=encoding) as f:
            content = f.read()

        # Check if old_text exists
        if old_text not in content:
            return {"error": f"Text not found in file: {old_text[:50]}..."}

        # Count occurrences
        count = content.count(old_text)
        if count > 1:
            return {"error": f"Text found {count} times - must be unique. Provide more context."}

        # Replace
        new_content = content.replace(old_text, new_text)

        # Write back
        with open(path_obj, 'w', encoding=encoding) as f:
            f.write(new_content)

        return {
            "path": str(path_obj),
            "size_bytes": len(new_content.encode(encoding)),
            "replacements": 1,
            "status": "edited"
        }
    except Exception as e:
        return {"error": str(e)}


@tool(
    name="delete_file",
    description="Delete a file permanently. Use with caution - this action cannot be undone.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute path to the file to delete"},
            "confirm": {"type": "boolean", "description": "Confirm deletion (must be true)", "default": False}
        },
        "required": ["path", "confirm"]
    },
    requires_approval=True
)
def delete_file(path: str, confirm: bool = False) -> Dict[str, Any]:
    """Delete a file permanently with confirmation."""
    try:
        if not confirm:
            return {"error": "Deletion requires explicit confirmation (confirm: true)"}

        path_obj = Path(path).expanduser().resolve()
        home = Path.home().resolve()

        # Security: only allow deleting within home directory
        try:
            path_obj.relative_to(home)
        except ValueError:
            return {"error": f"Access denied: path must be within home directory ({home})"}

        if not path_obj.exists():
            return {"error": f"File not found: {path}"}

        if not path_obj.is_file():
            return {"error": f"Not a file: {path}"}

        # Get file info before deletion
        file_size = path_obj.stat().st_size

        # Delete file
        path_obj.unlink()

        return {
            "path": str(path_obj),
            "size_bytes": file_size,
            "status": "deleted"
        }
    except Exception as e:
        return {"error": str(e)}


@tool(
    name="search_web",
    description="Search the web for current information, news, or answers to questions. Returns top results with snippets.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search query"},
            "num_results": {"type": "integer", "description": "Number of results to return (default 5, max 10)", "default": 5},
        },
        "required": ["query"]
    }
)
def search_web(query: str, num_results: int = 5) -> Dict[str, Any]:
    """Search the web using DuckDuckGo (via ddgs library)."""
    try:
        from ddgs import DDGS

        # Limit results
        num_results = min(max(1, num_results), 10)

        ddgs = DDGS()
        results = list(ddgs.text(query, max_results=num_results))

        formatted_results = []
        for r in results:
            formatted_results.append({
                "title": r.get("title", ""),
                "url": r.get("href", ""),
                "snippet": r.get("body", ""),
                "display_url": r.get("href", "")
            })

        return {
            "query": query,
            "results": formatted_results,
            "count": len(formatted_results)
        }

    except ImportError:
        return {"error": "ddgs non installato. Installa con: pip install ddgs"}
    except Exception as e:
        return {"error": f"Errore ricerca web: {str(e)}"}


# Auto-register builtin tools
def register_builtin_tools():
    """Register all builtin tools with the global registry."""
    registry = get_registry()
    # Tools are auto-registered via @tool decorator
    # This function ensures the module is loaded
    pass


# Initialize on import
register_builtin_tools()