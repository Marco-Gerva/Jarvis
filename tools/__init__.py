"""
JARVIS Tools Package
Function calling tools for agentic capabilities.

Called by: llm_local.py (via LocalLLM.chat with tools parameter)
User instruction: "ok" (proceed with agentic functions using llama3.2:3b)
No existing file serves this purpose - new tools module for function calling.
"""

from .registry import ToolRegistry, tool
from .builtin import get_system_stats, get_current_time, run_shell_command
from . import ha_tools  # noqa: F401 - registers @tool decorated HA functions
from . import filesystem_tools  # noqa: F401
from . import security_tools  # noqa: F401
from . import remote_device  # noqa: F401

__all__ = [
    "ToolRegistry",
    "tool",
    "get_system_stats",
    "get_current_time",
    "run_shell_command",
]
