# ha_websocket.py - Home Assistant WebSocket Listener for real-time events
import asyncio
import json
import logging
import threading
from typing import Callable, Optional, Dict, Any
from dataclasses import dataclass

import websockets
from loguru import logger

from config import get_settings


@dataclass
class HAEntityState:
    """Represents a Home Assistant entity state update."""
    entity_id: str
    state: str
    attributes: Dict[str, Any]
    last_changed: str
    last_updated: str


class HAWebSocketListener:
    """
    WebSocket listener for Home Assistant real-time events.

    Connects to HA WebSocket API and listens for:
    - state_changed events (entity updates)
    - call_service events
    - Other HA events

    Runs in a background thread with asyncio event loop.
    """

    def __init__(self, on_state_change: Optional[Callable[[HAEntityState], None]] = None,
                 on_event: Optional[Callable[[str, Dict], None]] = None):
        self.settings = get_settings()
        self.ws_url = self.settings.ha_ws_url
        self.token = self.settings.ha_token

        self.on_state_change = on_state_change
        self.on_event = on_event

        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._authenticated = False
        self._message_id = 0

        # Event subscriptions
        self._subscriptions = set()

    def _next_message_id(self) -> int:
        self._message_id += 1
        return self._message_id

    def start(self) -> bool:
        """Start the WebSocket listener in a background thread."""
        if self._running:
            logger.warning("HA WebSocket già in esecuzione")
            return True

        if not self.settings.ha_enabled or not self.ws_url or not self.token:
            logger.warning("⚠️ Home Assistant non configurato (HA_ENABLED, HA_WS_URL, HA_TOKEN)")
            return False

        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="HA-WebSocket")
        self._thread.start()

        # Wait briefly for connection to establish
        import time
        for _ in range(10):
            if self._authenticated:
                logger.success("✅ HA WebSocket connesso e autenticato")
                return True
            time.sleep(0.2)

        logger.warning("⚠️ HA WebSocket avviato ma autenticazione in corso...")
        return True

    def stop(self) -> None:
        """Stop the WebSocket listener."""
        self._running = False

        if self._ws and self._loop:
            # Schedule close on the event loop
            asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

        logger.info("🔌 HA WebSocket fermato")

    def _run_loop(self) -> None:
        """Run the asyncio event loop in background thread."""
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)

        try:
            self._loop.run_until_complete(self._connect_and_listen())
        except Exception as e:
            logger.error(f"❌ Errore HA WebSocket loop: {e}")
        finally:
            self._loop.close()
            self._loop = None

    async def _connect_and_listen(self) -> None:
        """Connect to HA WebSocket and listen for events."""
        try:
            logger.info(f"🔌 Connessione a HA WebSocket: {self.ws_url}")

            # Connect with auth header
            self._ws = await websockets.connect(
                self.ws_url,
                ping_interval=20,
                ping_timeout=10,
                close_timeout=5
            )

            # Wait for auth_required message
            msg = await self._ws.recv()
            data = json.loads(msg)

            if data.get("type") == "auth_required":
                # Send authentication
                await self._ws.send(json.dumps({
                    "type": "auth",
                    "access_token": self.token
                }))

                # Wait for auth result
                auth_msg = await self._ws.recv()
                auth_data = json.loads(auth_msg)

                if auth_data.get("type") == "auth_ok":
                    self._authenticated = True
                    logger.success("✅ HA WebSocket autenticato")

                    # Subscribe to state_changed events
                    await self._subscribe_events()

                    # Listen for messages
                    await self._listen()
                else:
                    logger.error(f"❌ HA WebSocket auth failed: {auth_data}")
            else:
                logger.error(f"❌ Unexpected first message: {data}")

        except websockets.exceptions.ConnectionClosed as e:
            logger.warning(f"⚠️ HA WebSocket chiuso: {e}")
        except Exception as e:
            logger.error(f"❌ Errore connessione HA WebSocket: {e}")
        finally:
            self._authenticated = False

    async def _subscribe_events(self) -> None:
        """Subscribe to HA events (state_changed, etc.)."""
        # Subscribe to state_changed events
        msg_id = self._next_message_id()
        await self._ws.send(json.dumps({
            "id": msg_id,
            "type": "subscribe_events",
            "event_type": "state_changed"
        }))

        # Wait for subscription result
        response = await self._ws.recv()
        data = json.loads(response)

        if data.get("success"):
            self._subscriptions.add("state_changed")
            logger.info("📡 Iscritto a eventi state_changed")
        else:
            logger.warning(f"⚠️ Subscribe state_changed failed: {data}")

        # Also subscribe to call_service events
        msg_id = self._next_message_id()
        await self._ws.send(json.dumps({
            "id": msg_id,
            "type": "subscribe_events",
            "event_type": "call_service"
        }))

        response = await self._ws.recv()
        data = json.loads(response)

        if data.get("success"):
            self._subscriptions.add("call_service")
            logger.info("📡 Iscritto a eventi call_service")

    async def _listen(self) -> None:
        """Listen for WebSocket messages."""
        try:
            async for message in self._ws:
                if not self._running:
                    break

                try:
                    data = json.loads(message)
                    await self._handle_message(data)
                except json.JSONDecodeError:
                    logger.warning(f"⚠️ Messaggio non-JSON da HA: {message[:100]}")
                except Exception as e:
                    logger.error(f"❌ Errore gestione messaggio HA: {e}")

        except websockets.exceptions.ConnectionClosed:
            logger.warning("⚠️ HA WebSocket connessione chiusa")
        except Exception as e:
            logger.error(f"❌ Errore ascolto HA WebSocket: {e}")

    async def _handle_message(self, data: Dict[str, Any]) -> None:
        """Handle incoming WebSocket message."""
        msg_type = data.get("type")

        if msg_type == "event":
            event = data.get("event", {})
            event_type = event.get("event_type")
            event_data = event.get("data", {})

            if event_type == "state_changed":
                await self._handle_state_changed(event_data)
            elif event_type == "call_service":
                await self._handle_call_service(event_data)
            else:
                # Forward other events
                if self.on_event:
                    try:
                        self.on_event(event_type, event_data)
                    except Exception as e:
                        logger.error(f"❌ Errore callback event: {e}")

        elif msg_type == "result":
            # Response to our subscription/command
            if not data.get("success", True):
                logger.warning(f"⚠️ HA command failed: {data}")

        elif msg_type == "pong":
            pass  # Keepalive

    async def _handle_state_changed(self, event_data: Dict[str, Any]) -> None:
        """Handle state_changed event."""
        entity_id = event_data.get("entity_id")
        new_state = event_data.get("new_state")
        old_state = event_data.get("old_state")

        if not entity_id or not new_state:
            return

        # Skip if state didn't actually change (e.g., attribute-only updates we don't care about)
        if old_state and old_state.get("state") == new_state.get("state"):
            # Still notify for attribute changes if needed
            pass

        # Create HAEntityState object
        state_obj = HAEntityState(
            entity_id=entity_id,
            state=new_state.get("state", "unknown"),
            attributes=new_state.get("attributes", {}),
            last_changed=new_state.get("last_changed", ""),
            last_updated=new_state.get("last_updated", "")
        )

        # Call callback
        if self.on_state_change:
            try:
                self.on_state_change(state_obj)
            except Exception as e:
                logger.error(f"❌ Errore callback state_change: {e}")

    async def _handle_call_service(self, event_data: Dict[str, Any]) -> None:
        """Handle call_service event (service calls made)."""
        domain = event_data.get("domain")
        service = event_data.get("service")
        service_data = event_data.get("service_data", {})

        logger.debug(f"🔧 HA Service call: {domain}.{service} -> {service_data}")

        if self.on_event:
            try:
                self.on_event("call_service", {
                    "domain": domain,
                    "service": service,
                    "data": service_data
                })
            except Exception as e:
                logger.error(f"❌ Errore callback call_service: {e}")

    def is_connected(self) -> bool:
        """Check if WebSocket is connected and authenticated."""
        return self._authenticated and self._ws is not None

    async def send_command(self, command: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Send a command to HA WebSocket and wait for result."""
        if not self.is_connected() or not self._ws:
            return {"error": "Not connected"}

        msg_id = self._next_message_id()
        command["id"] = msg_id

        future = self._loop.create_future()

        # Store future to correlate response
        self._pending_commands = getattr(self, '_pending_commands', {})
        self._pending_commands[msg_id] = future

        try:
            await self._ws.send(json.dumps(command))

            # Wait for result with timeout
            result = await asyncio.wait_for(future, timeout=10)
            return result
        except asyncio.TimeoutError:
            return {"error": "Timeout waiting for response"}
        except Exception as e:
            return {"error": str(e)}
        finally:
            self._pending_commands.pop(msg_id, None)

    def get_states(self) -> list:
        """Get all entity states via REST (fallback)."""
        # This would need an async call, for sync use the REST API from ha_tools
        return []


# Global instance
_ha_ws_listener: Optional[HAWebSocketListener] = None


def get_ha_websocket_listener(
    on_state_change: Optional[Callable[[HAEntityState], None]] = None,
    on_event: Optional[Callable[[str, Dict], None]] = None
) -> HAWebSocketListener:
    """Get or create the global HA WebSocket listener."""
    global _ha_ws_listener
    if _ha_ws_listener is None:
        _ha_ws_listener = HAWebSocketListener(on_state_change, on_event)
    return _ha_ws_listener


def start_ha_websocket(
    on_state_change: Optional[Callable[[HAEntityState], None]] = None,
    on_event: Optional[Callable[[str, Dict], None]] = None
) -> bool:
    """Start HA WebSocket listener."""
    listener = get_ha_websocket_listener(on_state_change, on_event)
    return listener.start()


def stop_ha_websocket() -> None:
    """Stop HA WebSocket listener."""
    global _ha_ws_listener
    if _ha_ws_listener:
        _ha_ws_listener.stop()
        _ha_ws_listener = None