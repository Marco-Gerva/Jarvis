"""
Honcho Memory Module

Replaces ConversationMemory with Honcho-backed persistent memory.
Maintains the same interface for drop-in replacement.
"""

import json
import logging
import asyncio
import threading
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from concurrent.futures import ThreadPoolExecutor

from honcho_service import HonchoService

logger = logging.getLogger(__name__)


class HonchoMemory:
    """
    Honcho-backed conversation memory.
    
    Implements the same interface as ConversationMemory for drop-in replacement:
    - add_message(role, content, tool_calls)
    - get_recent_messages(n)
    - clear()
    
    Uses Honcho sessions for persistence and context retrieval.
    """
    
    def __init__(
        self, 
        honcho_service: HonchoService, 
        session_id: str = "main",
        max_messages: int = 50
    ):
        self.honcho = honcho_service
        self.session_id = session_id
        self.max_messages = max_messages
        self._session = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="honcho-memory")
        logger.info(f"🧠 HonchoMemory inizializzato per sessione: {session_id}")
    
    def _run_async(self, coro):
        """Run an async coroutine in a separate thread with its own event loop."""
        future = self._executor.submit(asyncio.run, coro)
        return future.result()
    
    def add_message(
        self, 
        role: str, 
        content: str, 
        tool_calls: Optional[List[Dict]] = None
    ) -> None:
        """
        Add a message to memory and persist to Honcho.
        
        Args:
            role: Message role ("user" or "assistant")
            content: Message content
            tool_calls: Optional list of tool call dicts
        """
        if not self.honcho.is_healthy():
            logger.warning("⚠️ Honcho non disponibile, messaggio non salvato")
            return
        
        # Map role to peer_id
        peer_id = "user" if role == "user" else "jarvis"
        
        # Prepare metadata with tool_calls if present
        metadata = {}
        if tool_calls:
            metadata["tool_calls"] = tool_calls
        
        try:
            self._run_async(
                self.honcho.add_message(self.session_id, peer_id, content, metadata)
            )
            logger.debug(f"💾 Messaggio salvato in Honcho: {role} - {content[:50]}...")
        except Exception as e:
            logger.error(f"❌ Errore salvataggio messaggio Honcho: {e}")
    
    def get_recent_messages(self, n: int = 10) -> List[Dict[str, Any]]:
        """
        Get the last n messages for LLM context.
        
        Args:
            n: Number of recent messages to retrieve
            
        Returns:
            List of message dicts with role, content, timestamp
        """
        if not self.honcho.is_healthy():
            logger.warning("⚠️ Honcho non disponibile, ritorno lista vuota")
            return []
        
        try:
            messages = self._run_async(
                self.honcho.get_recent_messages(self.session_id, limit=n)
            )
            return messages
        except Exception as e:
            logger.error(f"❌ Errore recupero messaggi Honcho: {e}")
            return []
    
    def clear(self) -> None:
        """Clear current session memory (creates new session)."""
        # In Honcho, we can't easily delete messages, so we create a new session
        # by changing the session_id
        import uuid
        self.session_id = f"main-{uuid.uuid4().hex[:8]}"
        logger.info(f"🗑️ Memoria pulita, nuova sessione: {self.session_id}")
    
    def get_context_for_llm(self, tokens: int = 8000) -> Any:
        """
        Get prompt-ready context from Honcho for LLM injection.
        
        Args:
            tokens: Maximum tokens for context
            
        Returns:
            SessionContext with .to_openai() method
        """
        if not self.honcho.is_healthy():
            return None
        
        try:
            context = self._run_async(
                self.honcho.get_context(self.session_id, tokens=tokens)
            )
            return context
        except Exception as e:
            logger.error(f"❌ Errore recupero contesto Honcho: {e}")
            return None
    
    def get_cross_session_context(self, limit_per_session: int = 3) -> List[Dict[str, Any]]:
        """
        Get recent messages from all sessions for cross-session context.
        
        Args:
            limit_per_session: Max messages per session
            
        Returns:
            Combined list of messages from all sessions
        """
        if not self.honcho.is_healthy():
            return []
        
        try:
            messages = self._run_async(
                self.honcho.get_all_sessions_messages(limit_per_session)
            )
            return messages
        except Exception as e:
            logger.error(f"❌ Errore recupero contesto cross-session: {e}")
            return []
    
    def get_session_id(self) -> str:
        """Get current session ID."""
        return self.session_id
    
    def set_session_id(self, session_id: str) -> None:
        """Switch to a different session."""
        self.session_id = session_id
        logger.info(f"🔄 Cambiata sessione Honcho: {session_id}")
    
    def __del__(self):
        """Cleanup thread pool on deletion."""
        try:
            self._executor.shutdown(wait=False)
        except Exception:
            pass


# Backward compatibility alias
ConversationMemory = HonchoMemory
