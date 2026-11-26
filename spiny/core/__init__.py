"""Core of Sp1NY: the player, the segments and the framework of the visualisation plugins"""

from .plugin_management import (
    DataController,
    DataDock,
    plugin_entry_dict,
    register_plugin,
)
from .segment import Segment
from .wav import player

__all__ = ["DataDock", "DataController", "plugin_entry_dict", "register_plugin", "player", "Segment"]
