"""Keep secondary Y-axis tick numbers and titles apart at their rendered sizes."""
from __future__ import annotations


def standard_frame_key(figure, used, options, enlargement):
    """Only the regular single-axis view can reuse its tick objects."""
    if (used != {0} or options["secondary_x"] or not options["auto_x"]
            or not options["auto_y"][0] or options.get("x_ticks")
            or options.get("y_ticks", [None])[0]):
        return None
    return (*figure.bbox.size, figure.dpi, enlargement)


def reusable_axis(document, key, old_limits):
    """Keep only the current axes and ticks, never a rendered curve or result."""
    if key is None or getattr(document, 'frame_key', None) != key:
        return None
    base = document.plot_axes.get(0)
    if (base is None or document.figure.axes != [base] or base.child_axes
            or not old_limits or old_limits != document.plot_ranges
            or base.get_autoscalex_on() or base.get_autoscaley_on()):
        return None
    return base


def clear_plot_content(base):
    """Detach dynamic artists with their public removal hooks before replotting."""
    figure = base.figure
    legend = base.get_legend()
    if legend is not None:
        legend.remove()
    for group in (base.lines, base.patches, base.collections, base.images,
                  base.texts, base.artists, figure.texts, figure.artists):
        for item in tuple(group):
            item.remove()
    base.relim()
    if figure.canvas.toolbar is not None:
        figure.canvas.toolbar.update()


def fit_y_gaps(owner,scale):
    axes=owner.axes
    # A single Y axis only needs tick and label extents. Leave the expensive
    # curves, legend and captions to the final queued paint. Multiple Y axes
    # still need Matplotlib's joint spine/label layout before adjusting gaps.
    def measure():
        if len(axes) != 1:
            owner.canvas.draw()
        renderer = owner.canvas.get_renderer()
        if len(axes) == 1:
            axes[0].yaxis.get_tightbbox(renderer)
        return renderer
    renderer=measure();figure=owner.figure
    width=figure.bbox.width;left,right=figure.subplotpars.left,figure.subplotpars.right
    base=axes[0];base_x,base_width=base.bbox.x0,base.bbox.width;pad=16*scale
    left_delta=right_delta=0.;outer_left=outer_right=None
    def ticks(axis):return [t.get_window_extent(renderer) for t in axis.get_yticklabels() if t.get_visible() and t.get_text()]
    if 1 in axes and 2 not in axes and axes[1].yaxis.get_visible():
        boxes=ticks(axes[1])+[axes[1].yaxis.label.get_window_extent(renderer)]
        right_delta=max(0.,max(b.x1 for b in boxes)-(figure.bbox.x1-8*scale))
    if 3 not in axes and axes[0].yaxis.get_visible():
        boxes=ticks(axes[0])+[axes[0].yaxis.label.get_window_extent(renderer)]
        left_delta=max(0.,figure.bbox.x0+8*scale-min(b.x0 for b in boxes))
    if 1 in axes and 2 in axes and axes[1].yaxis.get_visible() and axes[2].yaxis.get_visible():
        inner=axes[1].yaxis.label.get_window_extent(renderer);labels=ticks(axes[2])
        outer=axes[2].yaxis.label.get_window_extent(renderer)
        if labels:
            overflow=max(0.,max([b.x1 for b in labels]+[outer.x1])-(figure.bbox.x1-8*scale))
            outer_right=base_x+base_width*axes[2].spines['right'].get_position()[1]-overflow
            right_delta=max(overflow,inner.x1+pad-outer_right)
    if 3 in axes and axes[0].yaxis.get_visible() and axes[3].yaxis.get_visible():
        inner=axes[0].yaxis.label.get_window_extent(renderer);labels=ticks(axes[3]);outer=axes[3].yaxis.label.get_window_extent(renderer)
        if labels:
            overflow=max(0.,figure.bbox.x0+8*scale-min([b.x0 for b in labels]+[outer.x0]))
            outer_left=base_x+base_width*axes[3].spines['left'].get_position()[1]+overflow
            left_delta=max(overflow,outer_left+pad-inner.x0)
    if not left_delta and not right_delta:return renderer
    available=max(0.,(right-left-.28)*width)
    if left_delta+right_delta>available:
        ratio=available/(left_delta+right_delta);left_delta*=ratio;right_delta*=ratio
    figure.subplots_adjust(left=left+left_delta/width,right=right-right_delta/width)
    base_x,base_width=base.bbox.x0,base.bbox.width
    if outer_right is not None:axes[2].spines['right'].set_position(('axes',(outer_right-base_x)/base_width))
    if outer_left is not None:axes[3].spines['left'].set_position(('axes',(outer_left-base_x)/base_width))
    return measure()
