"""Graphics items and view boxes shared by the plots: segments, selection, playhead and wheel"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pyqtgraph as pg
from pyqtgraph.GraphicsScene.mouseEvents import MouseClickEvent, MouseDragEvent
from pyqtgraph.Qt import QtCore, QtGui

from spiny.core import player
from spiny.core.segment import Segment
from spiny.gui import theme
from spiny.gui.shortcuts import wheel_action


class SelectablePlotItem(pg.PlotItem):
    """PlotItem using a SelectableViewBox instead of a standard pg.ViewBox

    Parameters
    ----------
    lock_y_axis : bool, optional
        True if the y axis cannot be zoomed or panned with the mouse. (default: False)
    kwargs
        Passed to pg.PlotItem (except viewBox, which is replaced)
    """

    def __init__(self, lock_y_axis: bool = False, **kwargs: Any) -> None:
        vb = SelectableViewBox(lock_y_axis=lock_y_axis)
        kwargs["viewBox"] = vb
        super().__init__(**kwargs)
        vb.setParentItem(self)


class LinkedInfiniteLine(pg.InfiniteLine):
    """Infinite line which can be linked to another one (the link is mutual)

    Parameters
    ----------
    linked_line : LinkedInfiniteLine, optional
        The line to link to. (default: None)
    pos, angle, pen, movable, bounds, hoverPen, label, labelOpts, span, markers, name
        See pg.InfiniteLine
    """

    def __init__(
        self,
        linked_line: LinkedInfiniteLine | None = None,
        pos: Any = None,
        angle: float = 90,
        pen: Any = None,
        movable: bool = False,
        bounds: Sequence[float] | None = None,
        hoverPen: Any = None,
        label: str | None = None,
        labelOpts: dict | None = None,
        span: tuple[float, float] = (0, 1),
        markers: list | None = None,
        name: str | None = None,
    ) -> None:
        super().__init__(pos, angle, pen, movable, bounds, hoverPen, label, labelOpts, span, markers, name)

        self._linked_line = linked_line
        if linked_line is not None:
            linked_line._linked_line = self


class PlayheadLine(pg.InfiniteLine):
    """Vertical line following the position of the player (polled: the audio thread must never touch Qt objects)"""

    def __init__(self) -> None:
        super().__init__(pos=0, movable=False, angle=90)
        self.applyTheme()
        self.setZValue(1000)  # Above everything, the annotation items are opaque
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._follow)
        self._timer.start()

    def applyTheme(self) -> None:
        """Draw the line in the colour of the current theme"""
        self.setPen(pg.mkPen(theme.color("playhead"), width=2))

    def _follow(self) -> None:
        """Move the line to the position of the player, when it is visible and it would really move on the screen"""
        widget = self.getViewWidget()
        view = self.getViewBox()
        if widget is None or view is None or not widget.isVisible():
            return

        # NOTE: when zoomed out, the position takes many polls to cross one pixel, and each move repaints the plot
        x_min, x_max = view.viewRange()[0]
        half_pixel = (x_max - x_min) / max(view.width(), 1.0) / 2
        position = player.position
        if abs(position - self.value()) >= half_pixel:
            self.setValue(position)


class SegmentItem(pg.LinearRegionItem):
    """Region of a plot showing a segment, whose boundaries can be dragged (a pg.LinearRegionItem)

    A double click zooms on the segment (or back), plays it with Ctrl, and removes it with Shift.

    Parameters
    ----------
    segment : Segment
        The segment shown (it is modified in place when the region is moved)
    movable : bool, optional
        True if the boundaries can be dragged. (default: True)
    related : sequence(SegmentItem), optional
        Items which take the same bounds as this one when they are set. (default: None)
    span, swapMode, clipItem, pen, hoverPen, bounds
        See pg.LinearRegionItem
    """

    def __init__(
        self,
        segment: Segment,
        movable: bool = True,
        related: Sequence[SegmentItem] | None = None,
        span: tuple[float, float] = (0, 1),
        swapMode: str | None = "sort",
        clipItem: pg.GraphicsObject | None = None,
        pen: Any = None,
        hoverPen: Any = None,
        bounds: Sequence[float] | None = None,
    ) -> None:
        pg.GraphicsObject.__init__(self)

        self._segment = segment
        self._related = list(related) if related is not None else []
        self._view_before_zoom: tuple[float, float] | None = None

        self.orientation = "vertical"
        self.blockLineSignal = False
        self.moving = False
        self.mouseHovering = False
        self.span = span
        self.swapMode = swapMode
        self.clipItem = clipItem

        self._boundingRectCache = None
        self._clipItemBoundsCache = None

        # note RedefinedLinearRegionItem.Horizontal and RedefinedLinearRegionItem.Vertical
        # are kept for backward compatibility.
        lineKwds = dict(
            movable=movable,
            bounds=bounds,
            span=span,
            pen=pen,
            hoverPen=hoverPen,
        )

        self.lines = [
            LinkedInfiniteLine(pos=QtCore.QPointF(self._segment.start_time, 0), angle=90, **lineKwds),
            LinkedInfiniteLine(pos=QtCore.QPointF(self._segment.end_time, 0), angle=90, **lineKwds),
        ]

        SegmentItem.applyTheme(self)  # NOTE: not self.applyTheme, a subclass is not initialised yet

        self.setMovable(movable)

        # Set the bounds

        for line in self.lines:
            line.setParentItem(self)
            line.sigPositionChangeFinished.connect(self.lineMoveFinished)
        self.lines[0].sigPositionChanged.connect(self._line0Moved)
        self.lines[1].sigPositionChanged.connect(self._line1Moved)
        self.sigRegionChangeFinished.connect(self._updateBounds)

    @property
    def segment(self) -> Segment:
        """Segment: The segment shown (modified in place when the item is moved)"""
        return self._segment

    def setRegion(self, bounds: Sequence[float]) -> None:
        """Set the values for the edges of the region. If related items have been specified, they are
        updated with the same bound values.

        Parameters
        ----------
        bounds : (float, float)
            the new (start, end) values

        """
        if bounds[1] < bounds[0]:
            self._segment.start_time = bounds[1]
            self._segment.end_time = bounds[0]
        else:
            self._segment.start_time = bounds[0]
            self._segment.end_time = bounds[1]
        bounds = (self._segment.start_time, self._segment.end_time)

        super().setRegion(bounds)

        for s in self._related:
            s.setRegion(bounds)

    def applyTheme(self) -> None:
        """Fill the segment with the colours of the current theme"""
        self.setBrush(QtGui.QBrush(theme.color("selection")))
        self.setHoverBrush(QtGui.QBrush(theme.color("selection_hover")))

    def mouseClickEvent(self, ev: MouseClickEvent) -> None:
        """Zoom on the segment (or back), play it with Ctrl, or remove it with Shift, on a double click

        Parameters
        ----------
        ev : MouseClickEvent
            The click event
        """
        super().mouseClickEvent(ev)

        # Check which key is pressed
        modifier_pressed = ev.modifiers()

        if (ev.buttons() == QtCore.Qt.LeftButton) and ev.double():
            if modifier_pressed == QtCore.Qt.KeyboardModifier.ControlModifier:
                player.play(start=self._segment.start_time, end=self._segment.end_time)
            elif modifier_pressed == QtCore.Qt.KeyboardModifier.ShiftModifier:
                self.parentWidget().removeSegment()
            elif modifier_pressed == QtCore.Qt.KeyboardModifier.NoModifier:
                self.toggleZoom()

    def toggleZoom(self) -> None:
        """Zoom on the segment, or go back to the view from which it has been zoomed on"""
        view = self.getViewBox()
        if self._view_before_zoom is None:
            self._view_before_zoom = tuple(view.viewRange()[0])
            view.setXRange(self._segment.start_time, self._segment.end_time)
        else:
            view.setXRange(*self._view_before_zoom, padding=0)
            self._view_before_zoom = None

    def _updateBounds(self, ev: pg.LinearRegionItem) -> None:
        """Update the segment from the positions of the lines

        Parameters
        ----------
        ev : SegmentItem
            The item whose region changed (sent by sigRegionChangeFinished)
        """
        self._segment.start_time = self.lines[0].getXPos()
        self._segment.end_time = self.lines[1].getXPos()


class WheelViewBox(pg.ViewBox):
    """View whose wheel (or trackpad) zooms or moves along the time axis, as configured (see spiny.gui.shortcuts)"""

    #: How much one notch of the wheel moves the view, as a fraction of its width
    PAN_PER_NOTCH = 0.1

    def wheelEvent(self, ev: Any, axis: int | None = None) -> None:
        """Zoom or move, depending on the direction of the wheel and on the Shift key

        Parameters
        ----------
        ev : QtWidgets.QGraphicsSceneWheelEvent
            The wheel event
        axis : int, optional
            The axis, when the event comes from an axis item: 0 for x, 1 for y. (default: None)
        """
        action = wheel_action(
            ev.orientation() == QtCore.Qt.Orientation.Horizontal,
            bool(ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier),
        )
        if axis == 1 or action == "zoom":
            super().wheelEvent(ev, axis)
        elif action == "pan" and self.state["mouseEnabled"][0]:
            x_min, x_max = self.viewRange()[0]
            self.translateBy(x=-self.PAN_PER_NOTCH * (x_max - x_min) * ev.delta() / 120)
            ev.accept()
        else:
            ev.ignore()


class SelectableViewBox(WheelViewBox):
    """View box of the waveform: a click moves the cursor of the player, a drag selects a region

    With Shift, a drag moves the view instead.

    Parameters
    ----------
    lock_y_axis : bool, optional
        True if the y axis cannot be zoomed or panned with the mouse. (default: False)
    args, kwargs
        Passed to pg.ViewBox
    """

    def __init__(self, lock_y_axis: bool = False, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._dragPoint: SegmentItem | None = None
        self._select = False

        self.setMouseEnabled(x=True, y=not lock_y_axis)
        self._lock_y_axis = lock_y_axis

    def mouseClickEvent(self, ev: MouseClickEvent) -> None:
        """Move the cursor of the player to the clicked time

        Parameters
        ----------
        ev : MouseClickEvent
            The click event
        """
        if ev.button() == QtCore.Qt.MouseButton.LeftButton:
            ev.accept()
            player.seek(self.mapToView(ev.pos()).x())
        else:
            super().mouseClickEvent(ev)

    def mouseDragEvent(self, ev: MouseDragEvent) -> None:
        """Select the region between the press and the mouse; with Shift, move the view instead

        Parameters
        ----------
        ev : MouseDragEvent
            The drag event
        """
        if not self._select and ev.modifiers() == QtCore.Qt.KeyboardModifier.ShiftModifier:
            super().mouseDragEvent(ev)
            return

        start = self.mapToView(ev.buttonDownPos()).x()
        end = self.mapToView(ev.pos()).x()
        if ev.isStart():
            if self._dragPoint is None:
                self._dragPoint = SegmentItem(Segment(start, end))
                self.parentWidget().addItem(self._dragPoint)
            else:
                self._dragPoint.setRegion((start, end))
            self._select = True
        elif ev.isFinish():
            self._select = False
        elif self._dragPoint is not None:
            self._dragPoint.setRegion((start, end))
        else:
            ev.ignore()
            return
        ev.accept()

    def scaleBy(
        self, s: Sequence[float] | None = None, center: Any = None, x: float | None = None, y: float | None = None
    ) -> None:
        """
        Scale by *s* around given center point (or center of view).
        *s* may be a pg.Point or tuple (x, y).

        Optionally, x or y may be specified individually. This allows the other
        axis to be left unaffected (note that using a scale factor of 1.0 may
        cause slight changes due to floating-point error).
        """
        if s is not None:
            x, y = s[0], s[1]

        if self._lock_y_axis:
            y = None

        affect = [x is not None, y is not None]
        if not any(affect):
            return

        scale = pg.Point([1.0 if x is None else x, 1.0 if y is None else y])

        if self.state["aspectLocked"] is not False:
            scale[0] = scale[1]

        vr = self.targetRect()
        center = pg.Point(vr.center()) if center is None else pg.Point(center)

        tl = center + (vr.topLeft() - center) * scale
        br = center + (vr.bottomRight() - center) * scale

        if not affect[0]:
            self.setYRange(tl.y(), br.y(), padding=0)
        elif not affect[1]:
            self.setXRange(tl.x(), br.x(), padding=0)
        else:
            self.setRange(QtCore.QRectF(tl, br), padding=0)

    def removeSegment(self) -> None:
        """Remove the highlighted region"""
        self.parentWidget().removeItem(self._dragPoint)
        self._dragPoint = None
