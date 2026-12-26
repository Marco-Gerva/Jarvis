# Conversation memory for persisting context between HUD messages and LLM processing
# Uses JSON file persistence for conversation history

import json
import os
from datetime import datetime, timezone

class ConversationMemory:
    """Simple conversation memory using JSON file persistence.
    
    Persists conversation context between HUD messages and LLM processing,
    allowing Jarvis to remember previous messages and maintain context.
    """
    
    def __init__(self, storage_path: str = "/srv/dati/jarvis/conversation_memory.json"):
        self.storage_path = storage_path
        self.current_session: list = []
        self._load()
    
    def _load(self):
        """Load memory from storage file."""
        if os.path.exists(self.storage_path):
            try:
                with open(self.storage_path, 'r') as f:
                    data = json.load(f)
                    self.current_session = data.get("messages", [])
            except (json.JSONDecodeError, IOError, KeyError):
                self.current_session = []
    
    def add_message(self, role: str, content: str):
        """Add a message to memory and persist."""
        self.current_session.append({
            "role": role,
            "content": content,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })
        self._save()
    
    def get_recent_messages(self, n: int = 10) -> list:
        """Get the last n messages for LLM context."""
        return self.current_session[-n:]
    
    def clear(self):
        """Clear current session memory."""
        self.current_session = []
        self._save()
    
    def _save(self):
        """Save memory to storage file."""
        try:
            os.makedirs(os.path.dirname(self.storage_path), exist_ok=True)
            with open(self.storage_path, 'w') as f:
                json.dump({"messages": self.current_session}, f, indent=2)
        except IOError:
            pass  # Non-critical if save fails
