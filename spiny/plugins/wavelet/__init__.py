"""Wavelet plugin: the continuous wavelet transform of a prosodic contour"""

# NOTE: requires the optional dependency wavelet_prosody_toolkit; import errors are reported by the plugin discovery
from spiny.core import register_plugin

from .control import WaveletController
from .extractor import WaveletExtractor, WaveletSettings
from .visualisation import WaveletPlotWidget

sp_extractor = WaveletExtractor()
sp_widget = WaveletPlotWidget(sp_extractor)
controller = WaveletController(sp_extractor, sp_widget)
register_plugin(controller)

__all__ = ["WaveletController", "WaveletExtractor", "WaveletPlotWidget", "WaveletSettings", "controller"]
