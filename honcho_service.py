"""
Honcho Service Module

Wrapper around Honcho Python SDK for Jarvis integration.
Manages peers, sessions, messages, and provides high-level memory operations.
"""

import asyncio
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

from honcho import Honcho
from honcho.types import ChatResponse
from config import get_settings, Settings

logger = logging.getLogger(__name__)


class HonchoService:
    """
    High-level service for Honcho memory operations in Jarvis.
    
    Manages:
    - Workspace: "jarvis" (single workspace for all Jarvis memory)
    - Peers: "user" (human) and "jarvis" (assistant)
    - Sessions: One per conversation thread (Telegram, Voice, HUD)
    - Messages: Stored with proper peer attribution
    """
    
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client: Optional[Honcho] = None
        self._user_peer = None
        self._jarvis_peer = None
        self._initialized = False
        self._init_lock = asyncio.Lock()
        # Thread pool for running sync Honcho SDK calls
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="honcho-sync")
    
    def _run_sync(self, func, *args, **kwargs):
        """Run a sync function in the thread pool."""
        loop = asyncio.get_event_loop()
        return loop.run_in_executor(self._executor, lambda: func(*args, **kwargs))
    
    async def initialize(self) -> None:
        """Initialize Honcho client, ensure workspace, and create peers."""
        async with self._init_lock:
            if self._initialized:
                return
            
            logger.info("🧠 Inizializzazione Honcho Service...")
            
            # Create Honcho client
            self.client = Honcho(
                api_key=self.settings.honcho_api_key or None,
                base_url=self.settings.honcho_base_url,
                workspace_id=self.settings.honcho_workspace_id,
            )
            
            # Ensure workspace exists and get peers
            await self._ensure_peers()
            
            self._initialized = True
            logger.info(f"✅ Honcho Service inizializzato (workspace: {self.settings.honcho_workspace_id})")
    
    async def _ensure_peers(self) -> None:
        """Create or get the user and jarvis peers."""
        # User peer (human)
        self._user_peer = self.client.peer(
            "user",
            metadata={"type": "human", "name": "User"}
        )
        
        # Jarvis peer (assistant)
        self._jarvis_peer = self.client.peer(
            "jarvis",
            metadata={"type": "assistant", "name": "Jarvis", "role": "personal_assistant"}
        )
        
        logger.debug(f"👤 User peer: {self._user_peer.id} (uid: {self._user_peer.uid})")
        logger.debug(f"🤖 Jarvis peer: {self._jarvis_peer.id} (uid: {self._jarvis_peer.uid})")
    
    def is_healthy(self) -> bool:
        """Check if Honcho service is healthy and initialized."""
        return self._initialized and self.client is not None
    
    def get_user_peer(self):
        """Get the user (human) peer."""
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        return self._user_peer
    
    def get_jarvis_peer(self):
        """Get the jarvis (assistant) peer."""
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        return self._jarvis_peer
    
    def get_or_create_session(self, session_id: str, metadata: Optional[Dict] = None):
        """
        Get or create a session for a conversation thread.
        
        Args:
            session_id: Unique identifier for the session (e.g., "telegram", "voice", "hud")
            metadata: Optional metadata for the session
            
        Returns:
            Session object with both peers attached
        """
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        
        session_metadata = metadata or {}
        session_metadata.setdefault("created_by", "jarvis")
        session_metadata.setdefault("session_type", session_id)
        
        session = self.client.session(
            session_id,
            metadata=session_metadata,
            peers=[self._user_peer, self._jarvis_peer]
        )
        
        return session
    
    async def add_message(
        self, 
        session_id: str, 
        peer_id: str, 
        content: str,
        metadata: Optional[Dict] = None
    ) -> Any:
        """
        Add a message to a session from a specific peer.
        
        Args:
            session_id: Session identifier
            peer_id: Either "user" or "jarvis"
            content: Message content
            metadata: Optional message metadata
            
        Returns:
            Created message object
        """
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        
        def _do_add():
            session = self.get_or_create_session(session_id)
            peer = self._user_peer if peer_id == "user" else self._jarvis_peer
            
            if peer_id not in ("user", "jarvis"):
                raise ValueError(f"Invalid peer_id: {peer_id}. Must be 'user' or 'jarvis'")
            
            message = peer.message(content)
            if metadata:
                pass
            
            session.add_messages([message])
            return message
        
        message = await self._run_sync(_do_add)
        logger.debug(f"💬 Added message to session '{session_id}' from '{peer_id}': {content[:50]}...")
        
        return message
    
    async def get_context(
        self, 
        session_id: str, 
        tokens: int = 10000,
        summary: bool = True
    ) -> Any:
        """
        Get prompt-ready context for a session.
        
        Args:
            session_id: Session identifier
            tokens: Maximum tokens for context
            summary: Whether to include summaries
            
        Returns:
            SessionContext object with .to_openai() method for LLM injection
        """
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        
        def _do_context():
            session = self.get_or_create_session(session_id)
            return session.context(summary=summary, tokens=tokens)
        
        return await self._run_sync(_do_context)
    
    async def chat(
        self, 
        query: str, 
        session_id: Optional[str] = None,
        peer_id: str = "user",
        reasoning_level: str = "low"
    ) -> str:
        """
        Ask Honcho a natural language question about a peer or session.
        
        Args:
            query: Natural language question
            session_id: Optional session to scope the query
            peer_id: Which peer to query ("user" or "jarvis")
            reasoning_level: "minimal", "low", "medium", "high", "max"
            
        Returns:
            Honcho's reasoning-grounded answer
        """
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        
        peer = self._user_peer if peer_id == "user" else self._jarvis_peer
        
        def _do_chat():
            if session_id:
                session = self.get_or_create_session(session_id)
                return peer.chat(query, session=session, reasoning_level=reasoning_level)
            else:
                return peer.chat(query, reasoning_level=reasoning_level)
        
        response = await self._run_sync(_do_chat)
        
        # Extract answer from response
        if hasattr(response, 'answer'):
            return response.answer
        elif hasattr(response, 'message') and response.message:
            return response.message.content
        else:
            return str(response)
    
    async def workspace_chat(
        self, 
        query: str, 
        session_id: Optional[str] = None,
        reasoning_level: str = "low"
    ) -> str:
        """
        Ask Honcho a question across the entire workspace (all peers/sessions).
        
        Args:
            query: Natural language question
            session_id: Optional session to scope message retrieval
            reasoning_level: "minimal", "low", "medium", "high", "max"
            
        Returns:
            Honcho's synthesized answer
        """
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        
        def _do_workspace_chat():
            return self.client.chat(
                query=query,
                session=session_id,
                reasoning_level=reasoning_level
            )
        
        response = await self._run_sync(_do_workspace_chat)
        
        if hasattr(response, 'answer'):
            return response.answer
        elif hasattr(response, 'message') and response.message:
            return response.message.content
        else:
            return str(response)
    
    async def search(
        self, 
        query: str, 
        limit: int = 10,
        session_id: Optional[str] = None
    ) -> List[Any]:
        """
        Search for messages in the workspace.
        
        Args:
            query: Search query
            limit: Maximum results
            session_id: Optional session to restrict search
            
        Returns:
            List of Message objects
        """
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        
        def _do_search():
            filters = {}
            if session_id:
                filters["session_id"] = session_id
            return self.client.search(query=query, filters=filters, limit=limit)
        
        return await self._run_sync(_do_search)
    
    async def get_recent_messages(self, session_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get recent messages from a session formatted for LLM context.
        
        Args:
            session_id: Session identifier
            limit: Maximum messages to return
            
        Returns:
            List of message dicts with role, content, timestamp
        """
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        
        def _do_recent():
            session = self.get_or_create_session(session_id)
            context = session.context(summary=False, tokens=8000)
            
            messages = []
            for msg in context.messages[-limit:]:
                role = "user" if msg.peer_id == self._user_peer.id else "assistant"
                messages.append({
                    "role": role,
                    "content": msg.content,
                    "timestamp": msg.created_at.isoformat() if msg.created_at else None
                })
            return messages
        
        return await self._run_sync(_do_recent)
    
    async def get_all_sessions_messages(self, limit_per_session: int = 3) -> List[Dict[str, Any]]:
        """
        Get recent messages from all sessions in the workspace for cross-session context.
        
        Args:
            limit_per_session: Max messages per session
            
        Returns:
            Combined list of messages from all sessions with session_id tag
        """
        if not self._initialized:
            raise RuntimeError("HonchoService not initialized. Call initialize() first.")
        
        def _do_all_sessions():
            # Get all sessions dynamically
            sessions_page = self.client.sessions(size=50)
            sessions = sessions_page.items if hasattr(sessions_page, 'items') else sessions_page
            
            all_messages = []
            
            for session_obj in sessions:
                session_id = session_obj.id
                try:
                    session = self.get_or_create_session(session_id)
                    context = session.context(summary=False, tokens=4000)
                    
                    for msg in context.messages[-limit_per_session:]:
                        role = "user" if msg.peer_id == self._user_peer.id else "assistant"
                        all_messages.append({
                            "role": role,
                            "content": msg.content,
                            "timestamp": msg.created_at.isoformat() if msg.created_at else None,
                            "session": session_id
                        })
                except Exception as e:
                    logger.debug(f"Session {session_id} non trovata o vuota: {e}")
                    continue
            
            all_messages.sort(key=lambda x: x.get("timestamp", ""))
            return all_messages
        
        return await self._run_sync(_do_all_sessions)
    
    async def shutdown(self) -> None:
        """Cleanup Honcho service."""
        logger.info("🛑 Arresto Honcho Service...")
        self._initialized = False
        self.client = None
        self._user_peer = None
        self._jarvis_peer = None
        # Shutdown thread pool
        self._executor.shutdown(wait=True)
        logger.info("✅ Honcho Service arrestato")
