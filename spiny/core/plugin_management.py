"""Framework of the visualisation plugins: the controller interface, the dock and the registration"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any, Literal

import pyqtgraph as pg
from pyqtgraph.dockarea import Dock
from pyqtgraph.Qt import QtWidgets

#: The longest visible part, in seconds, for which the plugins show their data (and the spectrograms compute it), by
#: default: it is set for all of them in the general group of the data tab
DEFAULT_MAX_DURATION = 30


class DataController:
    """Controller of a data plugin: links an extractor (computes the data) and a widget (renders it)

    A plugin which needs no configuration can use this class directly; subclasses add a control panel
    (setControlPanel) or copy its values to the extractor before extracting (extract).

    Parameters
    ----------
    name : str
        The name of the plugin, as displayed in the plugin list
    extractor : Any
        The object computing the data (it provides extract() and optionally release())
    widget : Any
        The widget rendering the data (a spiny.gui.widgets.DataWidget)
    overlays : collection(str) or "all", optional
        The names of the overlays which can be drawn on the data. This needs a y axis in Hz. (default: none)
    """

    _wav_plot: pg.PlotWidget
    overlays: Collection[str] | Literal["all"] = ()

    def __init__(self, name: str, extractor: Any, widget: Any, overlays: Collection[str] | Literal["all"] = ()) -> None:
        self.overlays = overlays
        self._name = name
        self._extractor = extractor
        self._widget = widget

    @property
    def name(self) -> str:
        """str: The name of the plugin (as displayed in the plugin list)"""
        return self._name

    @property
    def widget(self) -> QtWidgets.QWidget:
        """QtWidgets.QWidget: The widget rendering the data of the plugin"""
        return self._widget

    def supportsOverlay(self, name: str) -> bool:
        """Tell if an overlay can be drawn on the data of this plugin

        Parameters
        ----------
        name : str
            The name of the overlay

        Returns
        -------
        bool
            True if it can
        """
        return self.overlays == "all" or name in self.overlays

    def resetConfiguration(self) -> None:
        """Go back to the default configuration (the control panel is built again afterwards)"""

    def setMaxDuration(self, duration: int) -> None:
        """Change the longest visible range for which the data is shown (see DataWidget.setMaxDuration)

        Parameters
        ----------
        duration : int
            The duration, in seconds
        """
        set_max_duration = getattr(self._widget, "setMaxDuration", None)
        if set_max_duration is not None:
            set_max_duration(duration)

    def setWavPlot(self, wav_plot: pg.PlotWidget) -> None:
        """Define the waveform plot the data plot is linked to (x axis)

        Parameters
        ----------
        wav_plot : pg.PlotWidget
            The waveform plot
        """
        self._wav_plot = wav_plot

    def setControlPanel(self, panel: QtWidgets.QLayout) -> None:
        """Add the control panel of the plugin (subclasses add their own configuration widgets)

        Parameters
        ----------
        panel : QtWidgets.QLayout
            The layout receiving the panel
        """
        panel.addWidget(QtWidgets.QWidget())

    def extract(self) -> None:
        """Extract the data from the loaded signal and refresh the rendering"""
        self._extractor.extract()
        self.refresh()

    def refresh(self) -> None:
        """Refresh the rendering and link its time axis to the waveform"""
        self._widget.refresh()
        self._widget.setXLink(self._wav_plot)

    def release(self) -> None:
        """Free the data of the plugin, called when another plugin is selected

        The data is extracted again when the plugin is selected again, so keeping it would only
        waste memory. The widget and the extractor take part if they provide `clearImageData`
        and `release` respectively.
        """
        clear = getattr(self._widget, "clearImageData", None)
        if clear is not None:
            clear()
        release = getattr(self._extractor, "release", None)
        if release is not None:
            release()


class DataDock(Dock):
    """Dock hosting the widget of the selected data plugin

    Parameters
    ----------
    size : tuple(int, int)
        The default size of the dock
    """

    currentRow: int  # NOTE: defined by pg.Dock

    def __init__(self, size: tuple[int, int]) -> None:
        Dock.__init__(self, name="Place Hold", size=size)

        self._data_plot: Any = None

    @property
    def data_plot(self) -> Any:
        """DataWidget or pg.PlotWidget or None: The widget of the selected data plugin, if any"""
        return self._data_plot

    def removeWidget(self, widget: QtWidgets.QWidget) -> None:
        """Remove a widget from the dock (it is detached, not destroyed, so it can be shown again)

        Parameters
        ----------
        widget : QtWidgets.QWidget
            The widget to remove
        """
        self.widgets.remove(widget)
        self.layout.removeWidget(widget)
        widget.setParent(None)
        self.currentRow = self.currentRow - 1

    def setWidget(self, widget: QtWidgets.QWidget, name: str) -> None:
        """Replace the displayed data widget

        Parameters
        ----------
        widget : QtWidgets.QWidget
            The data widget (a DataWidget or a pg.PlotWidget)
        name : str
            The title of the dock
        """
        # Ensure widgets are removed
        if self._data_plot is not None:
            self.removeWidget(self._data_plot)

        # Now define new one
        self._data_plot = widget
        self._data_plot.hideAxis("bottom")
        self._data_plot.getAxis("left").setWidth(50)

        # Add plot
        self.addWidget(self._data_plot)

        # Update the name
        self.setTitle(name)


plugin_entry_dict: dict[str, DataController] = dict()


def register_plugin(controller: DataController) -> None:
    """Register a data plugin controller under its name

    Raises
    ------
    ValueError
        if a plugin with the same name is already registered
    """
    if controller.name in plugin_entry_dict:
        raise ValueError(f'A plugin named "{controller.name}" is already registered')
    plugin_entry_dict[controller.name] = controller
