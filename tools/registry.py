"""
Tool Registry for JARVIS Function Calling
Manages tool definitions and execution.
"""

import inspect
import json
import concurrent.futures
from typing import Callable, Dict, List, Any, Optional
from dataclasses import dataclass, field
from functools import wraps


@dataclass
class Tool:
    """Tool definition for function calling."""
    name: str
    description: str
    parameters: Dict[str, Any]  # JSON Schema
    function: Callable
    requires_approval: bool = False


class ToolRegistry:
    """Registry for managing and executing tools."""

    def __init__(self):
        self._tools: Dict[str, Tool] = {}
        # Thread pool for tool execution with timeout
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="tool-exec")
        self._default_timeout = 10  # seconds

    def register(self, tool: Tool) -> None:
        """Register a tool."""
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[Tool]:
        """Get tool by name."""
        return self._tools.get(name)

    def list_tools(self) -> List[Tool]:
        """List all registered tools."""
        return list(self._tools.values())

    def to_openai_format(self) -> List[Dict]:
        """Convert tools to OpenAI/Ollama function calling format."""
        result = []
        for tool in self._tools.values():
            result.append({
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters
                }
            })
        return result

    def execute(self, name: str, arguments: Dict[str, Any], approved: bool = False, timeout: Optional[float] = None) -> Any:
        """Execute a tool by name with arguments, with optional timeout."""
        tool = self._tools.get(name)
        if not tool:
            raise ValueError(f"Tool '{name}' not found")

        if tool.requires_approval and not approved:
            raise PermissionError(
                f"Tool '{name}' richiede conferma esplicita prima dell'esecuzione"
            )

        # Handle case where LLM passes empty string instead of empty dict
        if isinstance(arguments, str):
            if not arguments.strip():
                arguments = {}
            else:
                try:
                    import json
                    arguments = json.loads(arguments)
                except json.JSONDecodeError:
                    raise ValueError(f"Tool arguments must be a JSON object, got: {arguments}")

        # Validate required parameters
        required = tool.parameters.get("required", [])
        for param in required:
            if param not in arguments:
                raise ValueError(f"Missing required parameter: {param}")

        # Execute the function with timeout
        timeout = timeout or self._default_timeout
        future = self._executor.submit(tool.function, **arguments)
        try:
            result = future.result(timeout=timeout)
            return result
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise RuntimeError(f"Tool '{name}' timed out after {timeout}s")
        except Exception as e:
            raise RuntimeError(f"Tool '{name}' execution failed: {e}")


# Global registry instance
_registry = ToolRegistry()


def get_registry() -> ToolRegistry:
    """Get the global tool registry."""
    return _registry


def tool(
    name: str,
    description: str,
    parameters: Dict[str, Any],
    requires_approval: bool = False
):
    """
    Decorator to register a function as a tool.

    Usage:
        @tool(
            name="get_time",
            description="Get current time",
            parameters={"type": "object", "properties": {}, "required": []}
        )
        def get_time() -> str:
            return datetime.now().isoformat()
    """
    def decorator(func: Callable) -> Callable:
        tool_def = Tool(
            name=name,
            description=description,
            parameters=parameters,
            function=func,
            requires_approval=requires_approval
        )
        _registry.register(tool_def)

        @wraps(func)
        def wrapper(*args, **kwargs):
            return func(*args, **kwargs)
        return wrapper
    return decorator
