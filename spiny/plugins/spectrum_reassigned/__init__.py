"""Reassigned spectrogram plugin: the energy of each cell is moved to its centre of gravity in time and frequency

It is the spectrogram plugin with another analysis (see spiny.plugins.spectrum.extractor._reassigned_power).
"""

from spiny.core import register_plugin
from spiny.plugins.spectrum.control import SpectrumController
from spiny.plugins.spectrum.extractor import SpectrogramSettings, SpectrumExtractor
from spiny.plugins.spectrum.visualisation import SpectrogramPlotWidget

sp_extractor = SpectrumExtractor(SpectrogramSettings(reassigned=True))
sp_widget = SpectrogramPlotWidget(sp_extractor)
controller = SpectrumController(sp_extractor, sp_widget, "Reassigned spectrogram")
register_plugin(controller)

__all__ = ["controller"]
