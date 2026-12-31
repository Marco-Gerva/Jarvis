"""
Remote Agent for Jarvis
Runs on client devices (phone/PC) to allow Jarvis server to execute commands locally.
"""

import asyncio
import json
import logging
import os
import subprocess
import sys
from dataclasses import dataclass, asdict
from typing import Dict, Any, Optional
import websockets

logger = logging.getLogger(__name__)


@dataclass
class DeviceInfo:
    """Device information for registration."""
    device_id: str
    name: str
    platform: str
    platform_version: str
    hostname: str
    capabilities: list

    def __post_init__(self):
        if not self.device_id:
            import uuid
            self.device_id = str(uuid.uuid4())


class RemoteAgent:
    """Remote agent that connects to Jarvis server and executes commands locally."""

    def __init__(self, server_url: str, device_name: str, token: str = None):
        self.server_url = server_url
        self.device_name = device_name
        self.token = token
        self.websocket = None
        self.running = False
        
        # Load or generate persistent device_id
        self.device_id = self._load_or_generate_device_id()
        self.capabilities = self._get_capabilities()

    def _load_or_generate_device_id(self) -> str:
        """Load device_id from file or generate new one."""
        import uuid
        import platform
        
        id_file = os.path.expanduser("~/.jarvis_device_id")
        
        # Try to load existing
        if os.path.exists(id_file):
            try:
                with open(id_file, 'r') as f:
                    device_id = f.read().strip()
                    if device_id:
                        return device_id
            except:
                pass
        
        # Generate new based on hardware
        machine_id = platform.node() + platform.machine() + platform.processor()
        device_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, machine_id))
        
        # Save
        try:
            with open(id_file, 'w') as f:
                f.write(device_id)
        except:
            pass
        
        return device_id

    def _generate_device_id(self) -> str:
        """Generate a unique device ID based on hardware info (legacy)."""
        import uuid
        import platform
        machine_id = platform.node() + platform.machine() + platform.processor()
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, machine_id))

    def _get_capabilities(self) -> list:
        """Get list of device capabilities."""
        caps = ["shell", "filesystem", "notifications", "system_info"]
        # Check for SSH
        try:
            import subprocess
            subprocess.run(["which", "ssh"], capture_output=True, check=True)
            caps.append("ssh")
        except:
            pass
        # Check for ADB
        try:
            import subprocess
            subprocess.run(["which", "adb"], capture_output=True, check=True)
            caps.append("adb")
        except:
            pass
        # Check for KDE Connect
        try:
            import subprocess
            subprocess.run(["which", "kdeconnect-cli"], capture_output=True, check=True)
            caps.append("kdeconnect")
        except:
            pass
        return caps

    def get_device_info(self) -> DeviceInfo:
        """Get device info for registration."""
        import platform
        import socket
        return DeviceInfo(
            device_id=self.device_id,
            name=self.device_name,
            platform=platform.system(),
            platform_version=platform.version(),
            hostname=socket.gethostname(),
            capabilities=self.capabilities
        )

    async def connect(self):
        """Connect to Jarvis WebSocket server."""
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        # Add device info as query params
        device_info = self.get_device_info()
        params = f"?device_id={device_info.device_id}&name={device_info.name}&caps={','.join(device_info.capabilities)}"
        url = f"{self.server_url}{params}"

        logger.info(f"Connecting to {url}")
        self.websocket = await websockets.connect(
            url,
            extra_headers=headers,
            ping_interval=20,
            ping_timeout=10,
            close_timeout=10
        )
        logger.info("Connected to Jarvis server")

        # Send initial device info
        await self.send_message("device_register", asdict(self.get_device_info()))

    async def send_message(self, msg_type: str, payload: Dict[str, Any], request_id: str = None):
        """Send message to server."""
        from dataclasses import asdict
        from dataclasses import dataclass

        @dataclass
        class AgentMessage:
            type: str
            payload: Dict[str, Any]
            request_id: str = None

        msg = AgentMessage(type=msg_type, payload=payload, request_id=request_id)
        await self.websocket.send(json.dumps(asdict(msg)))

    async def handle_message(self, message: str):
        """Handle incoming message from server."""
        # CRITICAL DEBUG - see if we even receive the message
        logger.critical(f"🔥 MAC RECEIVED: {message[:200]}")
        
        try:
            data = json.loads(message)
            msg_type = data.get("type")
            payload = data.get("payload", {})
            request_id = data.get("request_id")

            # DEBUG
            logger.info(f"RECEIVED: type={msg_type}, payload={payload}, request_id={request_id}")

            if msg_type == "execute":
                logger.info(f"EXECUTE: action={payload.get('action')}, params={payload.get('params')}")
                await self.handle_execute(payload, request_id)
            elif msg_type == "ping":
                logger.info(f"PING received, sending pong")
                await self.send_message("pong", {}, request_id)
            elif msg_type == "get_capabilities":
                logger.info(f"GET_CAPABILITIES received")
                caps = self.get_device_info()
                await self.send_message("capabilities", asdict(caps), request_id)
            elif msg_type == "disconnect":
                logger.info("Server requested disconnect")
                self.running = False
            else:
                logger.warning(f"Unknown message type: {msg_type}")

        except Exception as e:
            logger.error(f"Error handling message: {e}")
            import traceback
            logger.error(traceback.format_exc())

    async def handle_execute(self, payload: Dict[str, Any], request_id: str):
        """Execute command on local device."""
        action = payload.get("action")
        params = payload.get("params", {})

        logger.critical(f"🔥 HANDLE_EXECUTE: action={action}, params={params}, request_id={request_id}")

        try:
            result = await self.execute_action(action, params)
            logger.critical(f"🔥 EXECUTE_RESULT: success=True, result={result}")
            await self.send_message("result", {"success": True, "data": result}, request_id)
            logger.critical(f"🔥 RESULT_SENT: request_id={request_id}")
        except Exception as e:
            logger.error(f"Execution error: {e}")
            import traceback
            logger.error(traceback.format_exc())
            await self.send_message("result", {"success": False, "error": str(e)}, request_id)
            logger.critical(f"🔥 ERROR_RESULT_SENT: request_id={request_id}")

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
        cwd = params.get("cwd", "~")
        cwd = os.path.expanduser(cwd)

        if not cmd:
            raise ValueError("command required")

        # Handle malformed commands from server (e.g., '"echo' instead of 'echo hello')
        original_cmd = cmd
        cmd = cmd.strip()
        if cmd.startswith('"') and cmd.endswith('"') and len(cmd) > 2:
            # Looks like a JSON-encoded string, unwrap it
            cmd = cmd[1:-1]
            logger.warning(f"Unwrapped JSON-quoted command: {original_cmd!r} -> {cmd!r}")
        elif cmd.startswith("'") and cmd.endswith("'") and len(cmd) > 2:
            cmd = cmd[1:-1]
            logger.warning(f"Unwrapped single-quoted command: {original_cmd!r} -> {cmd!r}")
        elif cmd.startswith('"') and not cmd.endswith('"'):
            # Dangling quote - server sent malformed command like '"echo'
            logger.warning(f"Malformed command (dangling quote): {original_cmd!r}, attempting recovery")
            cmd = cmd[1:]
        elif cmd.startswith("'") and not cmd.endswith("'"):
            logger.warning(f"Malformed command (dangling single quote): {original_cmd!r}, attempting recovery")
            cmd = cmd[1:]

        logger.info(f"EXEC_SHELL: {cmd!r} (timeout={timeout}s, cwd={cwd})")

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
            return {
                "stdout": "",
                "stderr": "Command timed out",
                "returncode": -1
            }

    async def _read_file(self, params: Dict) -> Dict:
        path = params.get("path")
        try:
            with open(os.path.expanduser(path), 'r') as f:
                content = f.read()
            return {"content": content, "success": True}
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _write_file(self, params: Dict) -> Dict:
        path = params.get("path")
        content = params.get("content", "")
        try:
            os.makedirs(os.path.dirname(os.path.expanduser(path)), exist_ok=True)
            with open(os.path.expanduser(path), 'w') as f:
                f.write(content)
            return {"success": True}
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _list_dir(self, params: Dict) -> Dict:
        path = params.get("path", "~")
        try:
            entries = []
            for entry in os.scandir(os.path.expanduser(path)):
                stat = entry.stat()
                entries.append({
                    "name": entry.name,
                    "is_dir": entry.is_dir(),
                    "size": stat.st_size,
                    "modified": stat.st_mtime
                })
            return {"entries": entries, "success": True}
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _file_info(self, params: Dict) -> Dict:
        path = params.get("path")
        try:
            stat = os.stat(os.path.expanduser(path))
            return {
                "name": os.path.basename(path),
                "size": stat.st_size,
                "is_dir": stat.st_mode & 0o40000 != 0,
                "modified": stat.st_mtime,
                "permissions": oct(stat.st_mode & 0o777),
                "success": True
            }
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _send_notification(self, params: Dict) -> Dict:
        title = params.get("title", "Jarvis")
        message = params.get("message", "")
        urgency = params.get("urgency", "normal")

        try:
            if sys.platform == "darwin":
                # macOS notification
                script = f'display notification "{message}" with title "{title}"'
                subprocess.run(["osascript", "-e", script], check=True)
            elif sys.platform == "linux":
                # Linux notification
                subprocess.run(["notify-send", "-u", urgency, title, message], check=True)
            else:
                return {"error": "Notifications not supported on this platform", "success": False}
            return {"success": True}
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _open_app(self, params: Dict) -> Dict:
        app = params.get("app")
        args = params.get("args", [])

        try:
            if sys.platform == "darwin":
                subprocess.run(["open", "-a", app] + args, check=True)
            elif sys.platform == "linux":
                subprocess.run([app] + args, check=True)
            else:
                return {"error": "Not supported on this platform", "success": False}
            return {"success": True}
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _open_url(self, params: Dict) -> Dict:
        url = params.get("url")
        try:
            if sys.platform == "darwin":
                subprocess.run(["open", url], check=True)
            elif sys.platform == "linux":
                subprocess.run(["xdg-open", url], check=True)
            else:
                return {"error": "Not supported on this platform", "success": False}
            return {"success": True}
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _get_clipboard(self, params: Dict) -> Dict:
        try:
            if sys.platform == "darwin":
                result = subprocess.run(["pbpaste"], capture_output=True, text=True, check=True)
            elif sys.platform == "linux":
                result = subprocess.run(["xclip", "-o", "-selection", "clipboard"], capture_output=True, text=True, check=True)
            else:
                return {"error": "Not supported", "success": False}
            return {"content": result.stdout, "success": True}
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _set_clipboard(self, params: Dict) -> Dict:
        text = params.get("text", "")
        try:
            if sys.platform == "darwin":
                subprocess.run(["pbcopy"], input=text, text=True, check=True)
            elif sys.platform == "linux":
                subprocess.run(["xclip", "-selection", "clipboard"], input=text, text=True, check=True)
            else:
                return {"error": "Not supported", "success": False}
            return {"success": True}
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _get_system_info(self, params: Dict) -> Dict:
        import psutil
        import platform
        try:
            return {
                "platform": platform.system(),
                "platform_version": platform.version(),
                "architecture": platform.machine(),
                "processor": platform.processor(),
                "hostname": platform.node(),
                "cpu_count": psutil.cpu_count(),
                "cpu_percent": psutil.cpu_percent(interval=1),
                "memory": {
                    "total": psutil.virtual_memory().total,
                    "available": psutil.virtual_memory().available,
                    "percent": psutil.virtual_memory().percent
                },
                "disk": {
                    "total": psutil.disk_usage('/').total,
                    "free": psutil.disk_usage('/').free,
                    "percent": psutil.disk_usage('/').percent
                },
                "boot_time": psutil.boot_time(),
                "success": True
            }
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _adb_command(self, params: Dict) -> Dict:
        command = params.get("command", "devices")
        try:
            result = subprocess.run(["adb"] + command.split(), capture_output=True, text=True, timeout=30)
            return {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "returncode": result.returncode,
                "success": result.returncode == 0
            }
        except Exception as e:
            return {"error": str(e), "success": False}

    async def _kdeconnect_command(self, params: Dict) -> Dict:
        command = params.get("command", "--list-devices")
        try:
            result = subprocess.run(["kdeconnect-cli"] + command.split(), capture_output=True, text=True, timeout=30)
            return {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "returncode": result.returncode,
                "success": result.returncode == 0
            }
        except Exception as e:
            return {"error": str(e), "success": False}

    async def run(self):
        """Main loop."""
        self.running = True
        await self.connect()

        try:
            async for message in self.websocket:
                await self.handle_message(message)
        except websockets.exceptions.ConnectionClosed:
            logger.warning("Connection closed")
        except Exception as e:
            logger.error(f"Agent error: {e}")
        finally:
            self.running = False


async def main():
    import argparse
    parser = argparse.ArgumentParser(description="Jarvis Remote Agent")
    parser.add_argument("--server", default="ws://192.168.178.79:9091", help="Jarvis WebSocket URL")
    parser.add_argument("--name", default=None, help="Device name")
    parser.add_argument("--token", default=None, help="Auth token")
    args = parser.parse_args()

    if not args.name:
        import platform
        args.name = platform.node()

    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)8s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    agent = RemoteAgent(args.server, args.name, args.token)
    await agent.run()


if __name__ == "__main__":
    asyncio.run(main())
