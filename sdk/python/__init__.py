"""MBI External Workflow Plugin SDK (Protocol v1).

Zero dependency on MBI core — external services can install or vendor this package
to register, claim credentials, and expose actions to an MBI Web Console.
"""

from .plugin import SDK_VERSION, ActionContext, Field, MBIPlugin, PluginResult, RowAction

__version__ = SDK_VERSION

__all__ = [
    "ActionContext",
    "Field",
    "MBIPlugin",
    "PluginResult",
    "RowAction",
    "SDK_VERSION",
    "__version__",
]
