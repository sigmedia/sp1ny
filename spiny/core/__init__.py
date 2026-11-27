"""Core of Sp1NY: the player, the segments and the framework of the visualisation plugins"""

from .plugin_management import (
    DEFAULT_MAX_DURATION,
    DataController,
    DataDock,
    plugin_entry_dict,
    register_plugin,
)
from .segment import Segment
from .wav import player

__all__ = [
    "DEFAULT_MAX_DURATION",
    "DataDock",
    "DataController",
    "plugin_entry_dict",
    "register_plugin",
    "player",
    "Segment",
]
