"""Main window: the plots, the control tabs, the toolbars and the menus"""

from __future__ import annotations

import importlib
import importlib.metadata
import itertools
import logging
import os
import pkgutil
import platform
import sys
import types
from collections.abc import Callable, Iterator
from typing import Any

from pyqtgraph.dockarea import DockArea
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

import spiny.overlays
import spiny.plugins  # NOTE: we can't use relative import as the prefix is used to validate the plugins

from .annotations import AnnotationToolBar
from .annotations import get_controller as get_annotation_controller
from .annotations.visualisation import AnnotationDock
from .core import DEFAULT_MAX_DURATION, DataController, DataDock, player, plugin_entry_dict
from .core.overlay import OverlayPanel
from .core.wav import OutputWidget, TransportWidget, ViewWidget
from .core.wav import get_controller as get_audio_controller
from .core.wav.visualisation import WavDock
from .gui.colormaps import COLORMAP_NAMES, colormap_ticks
from .gui.helpers.widgets import ExtendedComboBox, LabelledSlider
from .gui.shortcuts import shortcut
from .gui.shortcuts_dialog import ShortcutsDialog
from .gui.widgets import SMOOTHING_KERNELS


class VisualisationArea(DockArea):
    """Area of the main window stacking the data plot, the annotation tiers and the waveform

    Every plot shares the time axis of the waveform plot.
    """

    def __init__(self) -> None:
        DockArea.__init__(self)

        # NOTE: the sizes are only initial proportions, the docks can be resized by the user
        self._dock_wav = WavDock("Signal", (950, 20))
        self._dock_wav.wav_plot.setLabel("bottom", "Time")
        self._dock_coef = DataDock((950, 200))
        self._dock_annotation = AnnotationDock("Annotations", (950, 20), self._dock_wav.wav_plot)

        self.addDock(self._dock_wav, "left")
        self.addDock(self._dock_annotation, "top", self._dock_wav)
        self.addDock(self._dock_coef, "top", self._dock_annotation)

    def updateColorMap(self, cmap_name: str, inverse: bool) -> None:
        """Apply a colormap to the data plot

        Parameters
        ----------
        cmap_name : str
            The colormap name (one of spiny.gui.colormaps.COLORMAP_NAMES)
        inverse : bool
            True to reverse the colormap
        """
        if self._dock_coef.data_plot is not None:
            self._dock_coef.data_plot.setTicks(colormap_ticks(cmap_name, inverse))

    def updateSmoothing(self, smoothing: str) -> None:
        """Smooth the data plot once it is rendered

        Parameters
        ----------
        smoothing : str
            The name of the strategy (one of spiny.gui.widgets.SMOOTHING_KERNELS)
        """
        if self._dock_coef.data_plot is not None:
            self._dock_coef.data_plot.setSmoothing(smoothing)

    def selectPlugin(self, controller: DataController) -> None:
        """Extract the data of a plugin and show its widget in the data dock

        Parameters
        ----------
        controller : spiny.core.DataController
            The plugin controller
        """
        controller.setWavPlot(self._dock_wav.wav_plot)
        controller.extract()
        self._dock_coef.setWidget(controller.widget, controller.name)


# Discover plugins
def iter_namespace(ns_pkg: types.ModuleType) -> Iterator[pkgutil.ModuleInfo]:
    """List the modules of a namespace package

    Parameters
    ----------
    ns_pkg : module
        The package

    Returns
    -------
    iterator(pkgutil.ModuleInfo)
        The modules, with absolute names (so that they can be imported directly)
    """
    # Specifying the second argument (prefix) to iter_modules makes the
    # returned name an absolute name instead of a relative one. This allows
    # import_module to work without having to do additional modification to
    # the name.
    return pkgutil.iter_modules(ns_pkg.__path__, ns_pkg.__name__ + ".")


def discover_plugins() -> dict[str, types.ModuleType]:
    """Import every plugin package of spiny.plugins and spiny.overlays

    A plugin which fails to import (missing optional dependency, incompatible version, bug, ...) is
    reported and skipped: it must never prevent the application from starting.
    """
    logger = logging.getLogger(__name__)
    plugins = dict()
    for _, name, _ in itertools.chain(iter_namespace(spiny.plugins), iter_namespace(spiny.overlays)):
        try:
            plugins[name] = importlib.import_module(name)
        except Exception as ex:
            logger.warning('The plugin "%s" is not available: %s', name, ex)
            logger.debug("Plugin import failure", exc_info=True)
    return plugins


class GUIVisu(QtWidgets.QMainWindow):
    """Main window: player toolbars, plots (data, annotations, waveform) on the left, control tabs on the right"""

    DEFAULT_SIZE = QtCore.QSize(1400, 850)
    MINIMUM_SIZE = QtCore.QSize(720, 480)

    def __init__(self) -> None:
        super().__init__()
        self._addToolBar("Transport", TransportWidget())
        self._addToolBar("Output", OutputWidget())
        self._filename_label = QtWidgets.QLabel(str(player.filename or ""))
        self.statusBar().addPermanentWidget(self._filename_label)

        self._visualisation_area = VisualisationArea()
        self._addToolBar("View", ViewWidget(self._visualisation_area._dock_wav.wav_plot))
        tabs = QtWidgets.QTabWidget()
        tabs.addTab(self._createDataTab(), "Data/Visualization")
        tabs.addTab(self._createAnnotationTab(), "Annotations")
        tabs.addTab(self._createAudioTab(), "Audio")
        self._overlay_panel = OverlayPanel()
        tabs.addTab(self._overlay_panel, "Overlay")
        self._addToolBar("Annotations", AnnotationToolBar(self._annotation_layout))
        self._createMenuBar()

        # NOTE: without stretch factors, a splitter shares a new size in proportion to the current ones: the ratio stays
        self._main_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self._main_splitter.addWidget(self._visualisation_area)
        self._main_splitter.addWidget(tabs)
        self._main_splitter.setChildrenCollapsible(False)
        self._main_splitter.setObjectName("main_splitter")
        self._main_splitter.setHandleWidth(8)  # NOTE: the default is a few invisible pixels, hard to find and to grab
        self._main_splitter.setSizes([3 * self.DEFAULT_SIZE.width() // 4, self.DEFAULT_SIZE.width() // 4])
        self.setCentralWidget(self._main_splitter)

        # NOTE: an explicit minimum: otherwise, the toolbars of one row would forbid a window narrower than all of them
        self.setMinimumSize(self.MINIMUM_SIZE)
        self.resize(self.DEFAULT_SIZE)

        # Show the default plugin with the default colormap
        self.selectPlugin(self._plugin_list.currentText())
        self.selectColorMap(self._cmap_list.currentText(), self._inverse_cmap.isChecked())

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        """Put the toolbars on as many rows as the new width needs

        Parameters
        ----------
        event : QtGui.QResizeEvent
            The resize event
        """
        super().resizeEvent(event)
        used_widths: dict[QtCore.Qt.ToolBarArea, int] = {}
        for toolbar in self.findChildren(QtWidgets.QToolBar):
            area = self.toolBarArea(toolbar)
            used = used_widths.get(area, 0)
            width = toolbar.sizeHint().width()
            new_row = used > 0 and self.width() < used + width
            if new_row != self.toolBarBreak(toolbar):
                if new_row:
                    self.insertToolBarBreak(toolbar)
                else:
                    self.removeToolBarBreak(toolbar)
            used_widths[area] = width if new_row else used + width

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        """Close the window, unless the user wants to keep working on unsaved annotations

        Parameters
        ----------
        event : QtGui.QCloseEvent
            The close event
        """
        if self._annotation_layout.confirmDiscardChanges():
            super().closeEvent(event)
        else:
            event.ignore()

    def _addToolBar(self, title: str, widget: QtWidgets.QWidget) -> None:
        """Add a toolbar which can be moved along the top and the bottom of the window

        The contents are horizontal, hence no toolbar on the sides. A floating toolbar would be another window: the
        shortcuts of its buttons would not work while the main window is active.

        Parameters
        ----------
        title : str
            The title of the toolbar
        widget : QtWidgets.QWidget
            The contents of the toolbar
        """
        toolbar = self.addToolBar(title)
        toolbar.setAllowedAreas(QtCore.Qt.ToolBarArea.TopToolBarArea | QtCore.Qt.ToolBarArea.BottomToolBarArea)
        toolbar.setFloatable(False)
        toolbar.addWidget(widget)

    def _addMenuAction(
        self, menu: QtWidgets.QMenu, text: str, slot: Callable[[], Any], name: str = ""
    ) -> QtGui.QAction:
        """Add an entry to a menu

        Parameters
        ----------
        menu : QtWidgets.QMenu
            The menu
        text : str
            The text of the entry
        slot : callable
            What the entry does
        name : str, optional
            The name of its keyboard shortcut (see spiny.gui.shortcuts). (default: "", i.e. no shortcut)

        Returns
        -------
        QtGui.QAction
            The entry
        """
        action = QtGui.QAction(text, self)
        action.triggered.connect(slot)
        menu.addAction(action)
        if name:
            self._shortcut_actions[name] = action
            action.setShortcut(shortcut(name))
        return action

    def applyShortcuts(self) -> None:
        """Use the current shortcuts in the menus"""
        for name, action in self._shortcut_actions.items():
            action.setShortcut(shortcut(name))

    def _createMenuBar(self) -> None:
        """Create the menus: File (open an audio file, quit), Edit (undo, redo), Help (about, shortcuts)"""
        self._shortcut_actions: dict[str, QtGui.QAction] = {}

        file_menu = self.menuBar().addMenu("&File")
        self._addMenuAction(file_menu, "&Open wav...", self.openFile, "open_file")
        self._addMenuAction(file_menu, "E&xit", self.close, "quit")

        edit_menu = self.menuBar().addMenu("&Edit")
        self._undo_action = self._addMenuAction(edit_menu, "&Undo", self._annotation_layout.undo, "undo")
        self._redo_action = self._addMenuAction(edit_menu, "&Redo", self._annotation_layout.redo, "redo")
        edit_menu.addSeparator()
        self._addMenuAction(
            edit_menu, "Edit the &label on the annotation", self._annotation_layout.editLabel, "edit_label"
        )
        self._annotation_layout.historyChanged.connect(self._showHistory)
        self._showHistory()

        help_menu = self.menuBar().addMenu("&Help")
        self._addMenuAction(help_menu, "&Keyboard shortcuts...", self.showShortcuts)
        self._addMenuAction(help_menu, "&About Sp1NY...", self.showAbout)

    def _showHistory(self) -> None:
        """Enable undo and redo when they can do something"""
        self._undo_action.setEnabled(self._annotation_layout.can_undo)
        self._redo_action.setEnabled(self._annotation_layout.can_redo)

    def showShortcuts(self) -> None:
        """Show the keyboard shortcuts, which can be changed"""
        ShortcutsDialog(self).exec()

    def showAbout(self) -> None:
        """Show what the application is"""
        try:
            version = importlib.metadata.version("SpINY")
        except importlib.metadata.PackageNotFoundError:  # The standalone application has no package metadata
            version = "unknown"
        QtWidgets.QMessageBox.about(
            self,
            "About Sp1NY",
            f"<b>Sp1NY</b> {version}<br>Speech vIsualisation and aNnotation in pYthon<br><br>"
            f"Python {platform.python_version()}, Qt {QtCore.qVersion()}<br>GNU GPL v3 License<br>"
            '<a href="https://github.com/sigmedia/sp1ny">github.com/sigmedia/sp1ny</a>',
        )

    def _createDataTab(self) -> QtWidgets.QWidget:
        """Create the tab choosing the data plugin and the colormap; the plugin panel is added below them

        Returns
        -------
        QtWidgets.QWidget
            The tab
        """
        self._plugin_list = ExtendedComboBox(self)
        self._plugin_list.addItems(list(plugin_entry_dict))
        if "Raw DATA" in plugin_entry_dict:  # coefficients given on the command line are shown first
            self._plugin_list.setCurrentText("Raw DATA")
        self._current_controller: DataController | None = None
        self._plugin_list.currentTextChanged.connect(self.selectPlugin)

        self._cmap_list = ExtendedComboBox(self)
        self._cmap_list.addItems(list(COLORMAP_NAMES))
        self._cmap_list.currentTextChanged.connect(self.selectColorMap)
        self._inverse_cmap = QtWidgets.QCheckBox("")
        self._inverse_cmap.toggled.connect(self.invertColorMap)

        general_box_layout = QtWidgets.QGridLayout()
        general_box_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        general_box_layout.addWidget(QtWidgets.QLabel("Plugin"), 0, 0)
        general_box_layout.addWidget(self._plugin_list, 0, 1)
        general_box_layout.addWidget(QtWidgets.QLabel("Colormap"), 1, 0)
        general_box_layout.addWidget(self._cmap_list, 1, 1)
        general_box_layout.addWidget(QtWidgets.QLabel("Inverse"), 2, 0)
        general_box_layout.addWidget(self._inverse_cmap, 2, 1)
        self._smoothing_list = QtWidgets.QComboBox()
        self._smoothing_list.addItems(list(SMOOTHING_KERNELS))
        self._smoothing_list.setToolTip("Smoothing of the image, once the plugin has rendered it")
        self._smoothing_list.currentTextChanged.connect(self._visualisation_area.updateSmoothing)
        general_box_layout.addWidget(QtWidgets.QLabel("Smoothing"), 3, 0)
        general_box_layout.addWidget(self._smoothing_list, 3, 1)
        self._max_duration = LabelledSlider(1, 600, DEFAULT_MAX_DURATION, lambda v: f"{v} s")
        self._max_duration.setToolTip("The longest visible part for which a spectrogram is computed")
        self._max_duration.valueChanged.connect(self.setMaxDuration)
        general_box_layout.addWidget(QtWidgets.QLabel("Max visible duration"), 4, 0)
        general_box_layout.addWidget(self._max_duration, 4, 1)
        general_box = QtWidgets.QGroupBox("General Data Visualization")
        general_box.setLayout(general_box_layout)

        self._control_layout = QtWidgets.QVBoxLayout()
        self._control_layout.addWidget(general_box)
        self._control_layout.addStretch(1)  # The groups only take the height they need, from the top
        self._plugin_panel: QtWidgets.QWidget | None = None  # Added below the general box by selectPlugin

        content = QtWidgets.QWidget()
        content.setLayout(self._control_layout)
        tab = QtWidgets.QScrollArea()  # The window can be smaller than the panel of a plugin
        tab.setWidgetResizable(True)
        tab.setWidget(content)
        return tab

    def _createAnnotationTab(self) -> QtWidgets.QWidget:
        """Create the annotation tab, connected to the annotation dock

        Returns
        -------
        QtWidgets.QWidget
            The tab
        """
        self._annotation_layout = get_annotation_controller()
        self._annotation_layout.setView(self._visualisation_area._dock_annotation)
        self._annotation_layout.resetView()
        tab = QtWidgets.QWidget()
        tab.setLayout(self._annotation_layout)
        return tab

    def _createAudioTab(self) -> QtWidgets.QWidget:
        """Create the audio tab (current file, equalizer)

        Returns
        -------
        QtWidgets.QWidget
            The tab
        """
        self._audio_layout = get_audio_controller()
        self._audio_layout.setLoadHandler(self.openFile)
        self._audio_layout.setCurrentFile(str(player.filename or ""))
        tab = QtWidgets.QWidget()
        tab.setLayout(self._audio_layout)
        return tab

    def openFile(self) -> None:
        """Ask for an audio file and load it (see `loadWav`)"""
        options = QtWidgets.QFileDialog.Options()
        options |= QtWidgets.QFileDialog.DontUseNativeDialog
        # NOTE: how to concatente filters: "All Files (*);;Wav Files (*.wav)"
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Loading wav file", "", "Wav Files (*.wav);;All Files (*)", options=options
        )
        if filename:
            self.loadWav(filename)

    def loadWav(self, filename: str) -> None:
        """Load a new signal and refresh every view depending on it"""
        try:
            player.loadNewWav(filename)
        except Exception as ex:
            QtWidgets.QMessageBox.critical(self, "Loading wav file", f'Cannot load "{filename}":\n{ex}')
            return

        self._filename_label.setText(filename)
        self._audio_layout.setCurrentFile(filename)
        self._visualisation_area._dock_wav.wav_plot.refresh()
        self._annotation_layout.resetView()
        self.selectPlugin(self._plugin_list.currentText())  # Re-extract the data from the new signal

    def selectPlugin(self, current: str) -> None:
        """Show the plugin of the given name (its control panel and its data)

        The data of the previously shown plugin is released.

        Parameters
        ----------
        current : str
            The plugin name (ignored if it is not a registered plugin, e.g. while typing in the combo box)
        """
        # NOTE: this is here because we lack a better way to avoid issues during completion
        if current not in plugin_entry_dict:
            return

        controller = plugin_entry_dict[current]
        self._max_duration.setEnabled(hasattr(controller, "setMaxDuration"))  # NOTE: the others compute everything

        # The previous plugin is not displayed anymore: free its data (it is re-extracted when selected again)
        if (self._current_controller is not None) and (self._current_controller is not controller):
            self._current_controller.release()
        self._current_controller = controller

        if self._plugin_panel is not None:
            # NOTE: deferred deletion, destroying the panel synchronously (setParent(None)) can crash
            self._control_layout.removeWidget(self._plugin_panel)
            self._plugin_panel.hide()
            self._plugin_panel.deleteLater()

        # NOTE: the panel of a plugin may be several widgets or layouts: a container deletes them all at once
        self._plugin_panel = QtWidgets.QWidget()
        panel_layout = QtWidgets.QVBoxLayout(self._plugin_panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        controller.setControlPanel(panel_layout)
        reset = QtWidgets.QPushButton("Reset to defaults")
        reset.setToolTip("Go back to the default configuration of this plugin and to the default colormap")
        reset.setAutoDefault(False)
        reset.clicked.connect(self.resetPluginConfiguration)
        panel_layout.addWidget(reset)
        self._control_layout.insertWidget(1, self._plugin_panel)
        self._visualisation_area.selectPlugin(controller)
        self._visualisation_area.updateSmoothing(self._smoothing_list.currentText())
        self._overlay_panel.setVisualisation(controller, self._visualisation_area._dock_wav.wav_plot)
        self.selectColorMap(self._cmap_list.currentText(), self._inverse_cmap.isChecked())

    def setMaxDuration(self, value: int) -> None:
        """Change the longest visible part for which the plugins which have this setting (the spectrograms) compute

        Parameters
        ----------
        value : int
            The duration, in seconds
        """
        for controller in plugin_entry_dict.values():
            if hasattr(controller, "setMaxDuration"):
                controller.setMaxDuration(value)

    def resetPluginConfiguration(self) -> None:
        """Go back to the default configuration of the current plugin, and to the default general settings"""
        controller = self._current_controller
        if controller is not None:
            controller.resetConfiguration()
            self._cmap_list.setCurrentIndex(0)
            self._inverse_cmap.setChecked(False)
            self._smoothing_list.setCurrentIndex(0)
            self._max_duration.setValue(DEFAULT_MAX_DURATION)
            self.selectPlugin(controller.name)

    def invertColorMap(self, inverse: bool) -> None:
        """Reverse the colormap or not

        Parameters
        ----------
        inverse : bool
            True to reverse it
        """
        self.selectColorMap(None, inverse)

    def selectColorMap(self, cmap_name: str | None = None, inverse: bool | None = None) -> None:
        """Apply a colormap to the data plot

        Parameters
        ----------
        cmap_name : str, optional
            The colormap name (one of spiny.gui.colormaps.COLORMAP_NAMES). (default: None, i.e. the selected one)
        inverse : bool, optional
            True to reverse the colormap. (default: None, i.e. the state of the check box)
        """
        if cmap_name is None:
            cmap_name = self._cmap_list.currentText()
        if inverse is None:
            inverse = self._inverse_cmap.isChecked()
        self._visualisation_area.updateColorMap(cmap_name, inverse)


def install_exception_hook(parent: QtWidgets.QWidget | None = None) -> None:
    """Report the exceptions raised in Qt slots in a dialog (and in the log) instead of only on stderr"""
    logger = logging.getLogger("spiny")

    def hook(
        exc_type: type[BaseException], exc_value: BaseException, exc_traceback: types.TracebackType | None
    ) -> None:
        """Log an unhandled exception and show it in a dialog

        Parameters
        ----------
        exc_type : type
            The exception class
        exc_value : BaseException
            The exception
        exc_traceback : traceback
            The traceback
        """
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        logger.error("Unhandled exception", exc_info=(exc_type, exc_value, exc_traceback))
        QtWidgets.QMessageBox.critical(
            parent, "Unexpected error", f"{exc_type.__name__}: {exc_value}\n\nSee the log for the details."
        )

    sys.excepthook = hook


def build_gui(app: QtWidgets.QApplication) -> None:
    """Create the main window and run the application (blocks until the window is closed)

    Parameters
    ----------
    app : QtWidgets.QApplication
        The application
    """
    # Generate application
    app.aboutToQuit.connect(player.stop)

    # Plugins create widgets, so they are discovered only now that the application exists
    discover_plugins()
    win = GUIVisu()
    win.setWindowTitle("SpINY")
    install_exception_hook(win)

    # Start the application
    win.show()

    # NOTE: automated checks of the packaged application set SPINY_AUTOQUIT_MS to quit once the GUI is up
    autoquit = os.environ.get("SPINY_AUTOQUIT_MS")
    if autoquit:
        QtCore.QTimer.singleShot(int(autoquit), app.quit)

    if (sys.flags.interactive != 1) or not hasattr(QtCore, "PYQT_VERSION"):
        app.exec()
