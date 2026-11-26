"""Audio: the player, its controls and the waveform"""

from __future__ import annotations

from typing import Any

from .control import OutputWidget, TransportWidget, ViewWidget, get_controller
from .player import player as player

__all__ = ["player", "TransportWidget", "OutputWidget", "ViewWidget", "get_controller"]


def __getattr__(name: str) -> Any:
    """Create the audio control layout lazily when `spiny.core.wav.controller` is accessed

    Parameters
    ----------
    name : str
        The requested attribute

    Returns
    -------
    ControlLayout
        The audio control layout, for name == "controller"

    Raises
    ------
    AttributeError
        for any other name
    """
    # Backward compatibility: "from spiny.core.wav import controller" creates the controller lazily
    if name == "controller":
        return get_controller()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
