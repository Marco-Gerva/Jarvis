#!/usr/bin/env python3
"""
Jarvis Remote Agent
Runs on client devices (phone/PC) to allow Jarvis server to execute commands locally.
Connects to Jarvis WebSocket server and exposes local capabilities.
"""

import asyncio
import json
import os
import platform
import subprocess
import sys
import uuid
import logging
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, asdict
from datetime import datetime
import websockets
import ssl
import argparse

logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')
logger = logging.getLogger(__name__)

@dataclass
class DeviceInfo:
    device_id: str
    name: str
    platform: str
    platform_version: str
    hostname: str
    capabilities: List[str]
    last_seen: str

@dataclass
class AgentMessage:
    type: str
    payload: Dict[str, Any]
    request_id: Optional[str] = None

class RemoteAgent:
    def __init__(self, server_url: str, device_name: str = None, token: str = None):
        self.server_url = server_url
        self.token = token
        self.device_id = self._get_or_create_device_id()
        self.device_name = device_name or platform.node()
        self.websocket = None
        self.running = False
        self.pending_requests: Dict[str, asyncio.Future] = {}
        
    def _get_or_create_device_id(self) -> str:
        """Get or create persistent device ID."""
        id_file = os.path.expanduser("~/.jarvis_device_id")
        if os.path.exists(id_file):
            with open(id_file, 'r') as f:
                return f.read().strip()
        device_id = str(uuid.uuid4())
        with open(id_file, 'w') as f:
            f.write(device_id)
        return device_id

    def get_device_info(self) -> DeviceInfo:
        """Collect device information and capabilities."""
        caps = ["shell", "filesystem", "notifications", "system_info"]
        
        # Check for optional capabilities
        if self._check_adb():
            caps.append("adb")
        if self._check_kdeconnect():
            caps.append("kdeconnect")
        if self._check_ssh():
            caps.append("ssh")
            
        return DeviceInfo(
            device_id=self.device_id,
            name=self.device_name,
            platform=platform.system(),
            platform_version=platform.version(),
            hostname=platform.node(),
            capabilities=caps,
            last_seen=datetime.now().isoformat()
        )

    def _check_adb(self) -> bool:
        try:
            subprocess.run(["adb", "version"], capture_output=True, check=True)
            return True
        except:
            return False

    def _check_kdeconnect(self) -> bool:
        try:
            subprocess.run(["kdeconnect-cli", "--version"], capture_output=True, check=True)
            return True
        except:
            return False

    def _check_ssh(self) -> bool:
        try:
            subprocess.run(["ssh", "-V"], capture_output=True, check=True)
            return True
        except:
            return False

    async def connect(self):
        """Connect to Jarvis WebSocket server."""
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
            
        # Add device info as query params
        device_info = self.get_device_info()
        params = f"?device_id={self.device_id}&name={self.device_name}&caps={','.join(device_info.capabilities)}"
        url = f"{self.server_url}{params}"
        
        logger.info(f"Connecting to {url}")
        self.websocket = await websockets.connect(url, extra_headers=headers)
        logger.info("Connected to Jarvis server")
        
        # Send initial device info
        await self.send_message("device_register", asdict(device_info))

    async def send_message(self, msg_type: str, payload: Dict[str, Any], request_id: str = None):
        """Send message to server."""
        msg = AgentMessage(type=msg_type, payload=payload, request_id=request_id)
        await self.websocket.send(json.dumps(asdict(msg)))

    async def handle_message(self, message: str):
        """Handle incoming message from server."""
        try:
            data = json.loads(message)
            msg_type = data.get("type")
            payload = data.get("payload", {})
            request_id = data.get("request_id")
            
            if msg_type == "execute":
                await self.handle_execute(payload, request_id)
            elif msg_type == "ping":
                await self.send_message("pong", {}, request_id)
            elif msg_type == "get_capabilities":
                caps = self.get_device_info()
                await self.send_message("capabilities", asdict(caps), request_id)
            elif msg_type == "disconnect":
                logger.info("Server requested disconnect")
                self.running = False
            else:
                logger.warning(f"Unknown message type: {msg_type}")
                
        except Exception as e:
            logger.error(f"Error handling message: {e}")

    async def handle_execute(self, payload: Dict[str, Any], request_id: str):
        """Execute command on local device."""
        action = payload.get("action")
        params = payload.get("params", {})
        
        try:
            result = await self.execute_action(action, params)
            await self.send_message("result", {"success": True, "data": result}, request_id)
        except Exception as e:
            logger.error(f"Execution error: {e}")
            await self.send_message("result", {"success": False, "error": str(e)}, request_id)

    async def execute_action(self, action: str, params: Dict[str, Any]) -> Any:
        """Execute local action based on type."""
        handlers = {
            "shell": self._exec_shell,
            "read_file": self._read_file,
            "write_file": self._write_file,
            "list_dir": self._list_dir,
            "file_info": self._file_info,
            "notify": self._send_notification,
            "open_app": self._open_app,
            "open_url": self._open_url,
            "get_clipboard": self._get_clipboard,
            "set_clipboard": self._set_clipboard,
            "get_system_info": self._get_system_info,
            "adb": self._adb_command,
            "kdeconnect": self._kdeconnect_command,
        }
        
        if action not in handlers:
            raise ValueError(f"Unknown action: {action}")
            
        return await handlers[action](params)

    # --- Action handlers ---
    
    async def _exec_shell(self, params: Dict) -> Dict:
        cmd = params.get("command")
        timeout = params.get("timeout", 30)
        cwd = params.get("cwd", os.path.expanduser("~"))
        
        proc = await asyncio.create_subprocess_shell(
            cmd,
            cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return {
                "stdout": stdout.decode() if stdout else "",
                "stderr": stderr.decode() if stderr else "",
                "returncode": proc.returncode
            }
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise TimeoutError(f"Command timed out after {timeout}s")

    async def _read_file(self, params: Dict) -> str:
        path = params.get("path")
        if not path:
            raise ValueError("path required")
        path = os.path.expanduser(path)
        with open(path, 'r') as f:
            return f.read()

    async def _write_file(self, params: Dict) -> str:
        path = params.get("path")
        content = params.get("content", "")
        if not path:
            raise ValueError("path required")
        path = os.path.expanduser(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(content)
        return f"Written {len(content)} bytes to {path}"

    async def _list_dir(self, params: Dict) -> List[Dict]:
        path = params.get("path", os.path.expanduser("~"))
        path = os.path.expanduser(path)
        entries = []
        for name in sorted(os.listdir(path)):
            full = os.path.join(path, name)
            entries.append({
                "name": name,
                "type": "dir" if os.path.isdir(full) else "file",
                "size": os.path.getsize(full) if os.path.isfile(full) else None
            })
        return entries

    async def _file_info(self, params: Dict) -> Dict:
        path = params.get("path")
        if not path:
            raise ValueError("path required")
        path = os.path.expanduser(path)
        stat = os.stat(path)
        return {
            "path": path,
            "size": stat.st_size,
            "modified": stat.st_mtime,
            "is_dir": os.path.isdir(path),
            "permissions": oct(stat.st_mode)[-3:]
        }

    async def _send_notification(self, params: Dict) -> str:
        title = params.get("title", "Jarvis")
        message = params.get("message", "")
        urgency = params.get("urgency", "normal")
        
        system = platform.system()
        if system == "Linux":
            cmd = f'notify-send -u {urgency} "{title}" "{message}"'
            await self._exec_shell({"command": cmd})
        elif system == "Darwin":
            cmd = f'osascript -e \'display notification "{message}" with title "{title}"\''
            await self._exec_shell({"command": cmd})
        else:
            raise NotImplementedError(f"Notifications not implemented for {system}")
        return "Notification sent"

    async def _open_app(self, params: Dict) -> str:
        app = params.get("app")
        args = params.get("args", [])
        if not app:
            raise ValueError("app required")
        
        system = platform.system()
        if system == "Linux":
            cmd = [app] + args
        elif system == "Darwin":
            cmd = ["open", "-a", app] + args
        elif system == "Windows":
            cmd = ["start", "", app] + args
        else:
            raise NotImplementedError(f"Open app not implemented for {system}")
            
        proc = await asyncio.create_subprocess_exec(*cmd)
        return f"Started {app}"

    async def _open_url(self, params: Dict) -> str:
        url = params.get("url")
        if not url:
            raise ValueError("url required")
        
        system = platform.system()
        if system == "Linux":
            cmd = ["xdg-open", url]
        elif system == "Darwin":
            cmd = ["open", url]
        elif system == "Windows":
            cmd = ["start", "", url]
        else:
            raise NotImplementedError(f"Open URL not implemented for {system}")
            
        proc = await asyncio.create_subprocess_exec(*cmd)
        return f"Opened {url}"

    async def _get_clipboard(self, params: Dict) -> str:
        system = platform.system()
        if system == "Linux":
            result = await self._exec_shell({"command": "xclip -o -selection clipboard 2>/dev/null || xsel -b 2>/dev/null"})
        elif system == "Darwin":
            result = await self._exec_shell({"command": "pbpaste"})
        elif system == "Windows":
            result = await self._exec_shell({"command": "powershell -command Get-Clipboard"})
        else:
            raise NotImplementedError
        return result.get("stdout", "")

    async def _set_clipboard(self, params: Dict) -> str:
        text = params.get("text", "")
        system = platform.system()
        if system == "Linux":
            cmd = f'echo "{text}" | xclip -selection clipboard'
            await self._exec_shell({"command": cmd})
        elif system == "Darwin":
            cmd = f'echo "{text}" | pbcopy'
            await self._exec_shell({"command": cmd})
        elif system == "Windows":
            cmd = f'powershell -command "Set-Clipboard -Value \\"{text}\\""'
            await self._exec_shell({"command": cmd})
        else:
            raise NotImplementedError
        return "Clipboard set"

    async def _get_system_info(self, params: Dict) -> Dict:
        return {
            "platform": platform.system(),
            "platform_version": platform.version(),
            "architecture": platform.machine(),
            "hostname": platform.node(),
            "python_version": platform.python_version(),
            "cwd": os.getcwd(),
            "user": os.getenv("USER") or os.getenv("USERNAME"),
            "cores": os.cpu_count(),
        }

    async def _adb_command(self, params: Dict) -> Dict:
        cmd = params.get("command", "devices")
        full_cmd = f"adb {cmd}"
        return await self._exec_shell({"command": full_cmd})

    async def _kdeconnect_command(self, params: Dict) -> Dict:
        cmd = params.get("command", "--list-devices")
        full_cmd = f"kdeconnect-cli {cmd}"
        return await self._exec_shell({"command": full_cmd})

    async def run(self):
        """Main agent loop."""
        self.running = True
        
        while self.running:
            try:
                await self.connect()
                async for message in self.websocket:
                    await self.handle_message(message)
            except websockets.exceptions.ConnectionClosed:
                logger.warning("Connection closed, reconnecting in 5s...")
                await asyncio.sleep(5)
            except Exception as e:
                logger.error(f"Connection error: {e}, reconnecting in 5s...")
                await asyncio.sleep(5)


async def main():
    parser = argparse.ArgumentParser(description="Jarvis Remote Agent")
    parser.add_argument("--server", default="ws://192.168.178.79:9091", help="Jarvis WebSocket URL")
    parser.add_argument("--name", help="Device name")
    parser.add_argument("--token", help="Auth token")
    parser.add_argument("--daemon", action="store_true", help="Run as daemon")
    args = parser.parse_args()

    agent = RemoteAgent(args.server, args.name, args.token)
    
    try:
        await agent.run()
    except KeyboardInterrupt:
        logger.info("Shutting down...")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
