"""Qt plotting backend loaded when the first canvas is requested."""
import matplotlib

matplotlib.use("QtAgg")
matplotlib.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Microsoft YaHei", "DejaVu Sans"],
                          "axes.unicode_minus": False, "font.size": 9, "svg.fonttype": "none"})
from shiboken6 import isValid
from matplotlib.figure import Figure
from matplotlib.text import Text
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT


class PlotCanvas(FigureCanvasQTAgg):
    """Do not allocate an Agg image for a not-yet-plotted MDI document."""
    def __init__(self,figure):
        self.plot_ready=False
        self._deferred_resize = False
        self.clear_drag()
        super().__init__(figure)

    def clear_drag(self):
        self._drag_frame = self._drag_background = None

    def draw(self):
        self._deferred_resize = False
        self.clear_drag()
        super().draw()

    def draw_idle(self):
        self.clear_drag()
        if self.plot_ready and isValid(self):
            super().draw_idle()

    def draw_drag(self, artists):
        """Coalesce pointer moves like draw_idle, keeping just the latest frame."""
        if not self.plot_ready or not isValid(self):
            return
        self._drag_frame = tuple(artists)
        super().draw_idle()

    def _paint_drag(self, artists):
        renderer = self.get_renderer()
        cache = self._drag_background
        if cache is None or cache[0] is not renderer or cache[1] != artists:
            # Exclude moving artists only while capturing the clean background.
            # Saving/printing and a normal redraw always see the complete graph.
            flags = [artist.get_animated() for artist in artists]
            try:
                for artist in artists:
                    artist.set_animated(True)
                self.draw()
                cache = (renderer, artists, self.copy_from_bbox(self.figure.bbox))
            finally:
                for artist, animated in zip(artists, flags):
                    artist.set_animated(animated)
            self._drag_background = cache
        else:
            self.restore_region(cache[2])
        for artist in artists:
            if artist.get_visible():
                artist.draw(renderer)
        self.update()

    def _defer_covered_resize(self):
        # Qt shrinks the previous maximized MDI child behind the next one.
        # Skip rasterising that intermediate size, but don't pin a full-screen
        # RGBA buffer per document through Matplotlib's cached text renderers.
        old = getattr(self, 'renderer', None)
        if old is None or not self.isVisible() or self._deferred_resize:
            return False
        width, height = self.figure.bbox.size
        if (width >= old.width and height >= old.height) or not self.visibleRegion().isEmpty():
            return False
        if self.get_renderer() is not old:
            for label in self.figure.findobj(Text):
                if getattr(label, '_renderer', None) is old:
                    label._renderer = None
        self._deferred_resize = True
        self._draw_pending = False
        return True

    def paintEvent(self, event):
        if self._deferred_resize and self.plot_ready:
            if self.visibleRegion().isEmpty():
                return
            # A tile/cascade or closing the front document can expose this
            # canvas without a new resize event. QtAgg drains pending draws here.
            self._draw_pending = True
        super().paintEvent(event)

    def _draw_idle(self):
        # Matplotlib schedules this callback without a Qt receiver. It may run
        # after the MDI document has destroyed the canvas's native widget.
        if not isValid(self):
            self._draw_pending = False
            return
        if not self._draw_pending or self.width() <= 0 or self.height() <= 0:
            self._draw_pending = False
            return
        try:
            if self._drag_frame:
                artists, self._drag_frame = self._drag_frame, None
                self._draw_pending = False
                self._paint_drag(artists)
                return
            if self._defer_covered_resize():
                return
        except Exception:
            # Do not let a failed optimization escape the Qt event loop.
            self.clear_drag()
            self._draw_pending = True
        super()._draw_idle()
