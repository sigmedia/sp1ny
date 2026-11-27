"""Wavelet plugin: the continuous wavelet transform of a prosodic contour"""

# NOTE: uses the optional wavelet_prosody_toolkit if it is installed. It is only imported when the transform is
#       computed, so here we only check that it can be: the plugin discovery reports the error.
import importlib.util

from spiny.core import register_plugin

if importlib.util.find_spec("wavelet_prosody_toolkit") is None:
    raise ModuleNotFoundError("the optional dependency wavelet_prosody_toolkit is not installed")
if importlib.util.find_spec("wavelet_prosody_toolkit.prosody_tools") is None:
    raise ModuleNotFoundError(
        "wavelet_prosody_toolkit is installed without its prosody_tools subpackage (version 1.1.0 does not ship it:"
        " install a later one, or install it in editable mode)"
    )

from .control import WaveletController
from .extractor import WaveletExtractor, WaveletSettings
from .visualisation import WaveletPlotWidget

sp_extractor = WaveletExtractor()
sp_widget = WaveletPlotWidget(sp_extractor)
controller = WaveletController(sp_extractor, sp_widget)
register_plugin(controller)

__all__ = ["WaveletController", "WaveletExtractor", "WaveletPlotWidget", "WaveletSettings", "controller"]
