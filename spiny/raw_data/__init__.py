"""Raw data plugin: precomputed coefficients read from a binary file"""

from spiny.core import register_plugin

from .control import RawDataController
from .extractor import RawDataExtractor
from .visualisation import RawDataPlotWidget

extractor = RawDataExtractor()
widget = RawDataPlotWidget(extractor)
controller = RawDataController(extractor, widget)

register_plugin(controller)

__all__ = ["RawDataExtractor", "RawDataPlotWidget", "RawDataController", "controller"]
