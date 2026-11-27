"""The configuration file of the user: the theme, the keyboard shortcuts, the wheel and the spectrograms

See examples/config.yaml for every setting and its default value. A mistake in the file is reported in the log and
that setting keeps its default: it must never prevent the application from starting.
"""

from __future__ import annotations

import logging
import os
import pathlib
from typing import Any

import yaml
from pyqtgraph.Qt import QtCore, QtGui

from spiny.gui.shortcuts import (
    DEFAULT_SHORTCUTS,
    SHORTCUTS,
    configure_shortcuts,
    configure_wheel,
)
from spiny.gui.theme import THEMES, configure_themes

logger = logging.getLogger(__name__)

_config_path: pathlib.Path | None = None  # The file of `load_config`

#: The settings of the spectrograms. "reassigned_reference": how the maximum the levels of the reassigned spectrogram
#: are relative to is found: "exact" analyses the whole signal (seconds on a long recording, for every change of an
#: analysis setting), "cheaper" a part of it spread over the signal (constant time; the brightest cells can be a few
#: dB off)
SPECTROGRAM: dict[str, str] = {"reassigned_reference": "cheaper"}

#: The values each spectrogram setting accepts
SPECTROGRAM_CHOICES: dict[str, tuple[str, ...]] = {"reassigned_reference": ("exact", "cheaper")}


def configure_spectrogram(overrides: dict[str, Any]) -> None:
    """Change the settings of the spectrograms; a mistake is reported in the log and that setting keeps its value

    Parameters
    ----------
    overrides : dict
        The settings to change
    """
    for name, value in overrides.items():
        if name not in SPECTROGRAM:
            logger.warning(
                'Configuration: unknown spectrogram setting "%s", available: %s', name, ", ".join(SPECTROGRAM)
            )
        elif value not in SPECTROGRAM_CHOICES[name]:
            logger.warning(
                'Configuration: invalid value for "%s": %s (%s)', name, value, ", ".join(SPECTROGRAM_CHOICES[name])
            )
        else:
            SPECTROGRAM[name] = value


def default_config_path() -> pathlib.Path:
    """Give where the configuration file is looked for, when none is given on the command line

    Returns
    -------
    pathlib.Path
        spiny/config.yaml in the configuration directory of the user (~/.config on Linux)
    """
    config_directory = QtCore.QStandardPaths.writableLocation(
        QtCore.QStandardPaths.StandardLocation.GenericConfigLocation
    )
    return pathlib.Path(config_directory) / "spiny" / "config.yaml"


def save_shortcuts() -> None:
    """Write the shortcuts which are not the default ones in the configuration file

    The other settings of the file are kept, not its comments.

    Raises
    ------
    OSError
        if the file cannot be written
    yaml.YAMLError
        if the file exists and is not valid: it is left as it is
    """
    path = (default_config_path() if _config_path is None else _config_path).resolve()
    config = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
    config = config if isinstance(config, dict) else {}
    # NOTE: compared as keys and not as texts: "Delete" and "Del" are the same key
    config["shortcuts"] = {
        action: key
        for action, key in SHORTCUTS.items()
        if QtGui.QKeySequence(key) != QtGui.QKeySequence(DEFAULT_SHORTCUTS[action])
    }
    if not config["shortcuts"]:
        del config["shortcuts"]

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _section(config: dict[str, Any], name: str) -> dict[str, Any]:
    """Read a section of the configuration

    Parameters
    ----------
    config : dict
        The configuration
    name : str
        The name of the section

    Returns
    -------
    dict
        The section (empty if it is missing or not a mapping)
    """
    section = config.get(name) or {}
    if not isinstance(section, dict):
        logger.warning('Configuration: "%s" must be a mapping, it is ignored', name)
        return {}
    return section


def load_config(path: str | os.PathLike | None = None) -> str:
    """Read the configuration file and apply its shortcuts and its colours

    Parameters
    ----------
    path : str or pathlib.Path, optional
        The configuration file. (default: None, i.e. `default_config_path`, which does not have to exist)

    Returns
    -------
    str
        The name of the theme to start with
    """
    global _config_path
    path = default_config_path() if path is None else pathlib.Path(path)
    _config_path = path
    if not path.is_file():
        return "light"

    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as ex:
        logger.warning('Cannot read the configuration file "%s": %s', path, ex)
        return "light"
    if not isinstance(config, dict):
        logger.warning('The configuration file "%s" must contain a mapping, it is ignored', path)
        return "light"

    for key in config.keys() - {"theme", "themes", "shortcuts", "wheel", "spectrogram"}:
        logger.warning('Configuration: unknown setting "%s"', key)

    configure_themes(_section(config, "themes"))
    configure_shortcuts(_section(config, "shortcuts"))
    configure_wheel(_section(config, "wheel"))
    configure_spectrogram(_section(config, "spectrogram"))

    theme_name = config.get("theme", "light")
    if not isinstance(theme_name, str) or theme_name not in THEMES:
        logger.warning('Configuration: unknown theme "%s", available themes are: %s', theme_name, ", ".join(THEMES))
        return "light"
    return theme_name
