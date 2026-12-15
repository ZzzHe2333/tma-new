"""Temporary frames in the existing export margin."""
from contextlib import contextmanager

from .sample_identity import recognize_sample

COLORS = {"experiment": "#F6DCE6", "production_a": "#F9E2CB",
          "production_b": "#F9E2CB", "external": "#DDEEDC"}
FALLBACK = "#E7E7EA"
NORMALIZED_YELLOW_FRACTION = .0243
NORMALIZED_DASH_COUNT = 24


def frame_color(identities):
    colors = [COLORS.get(item.kind, FALLBACK) if item else FALLBACK for item in identities]
    # Mixed/unknown overlays must not suggest a single known sample category.
    return colors[0] if colors and len(set(colors)) == 1 else FALLBACK


def dataset_frame_color(datasets):
    identities = []
    for ds in datasets:
        sample = recognize_sample(ds.name)
        filename = recognize_sample(ds.path.stem)
        if sample and filename and COLORS.get(sample.kind) != COLORS.get(filename.kind):
            identities.append(None)
        else:
            identities.append(sample or filename)
    return frame_color(identities)


@contextmanager
def export_frame(figure, color=FALLBACK, *, normalized=False, overlay=False):
    from matplotlib.patches import Rectangle
    width, height = figure.get_size_inches()
    margin = .13
    linewidth = 7
    bounds = ((-margin / width, -margin / height),
              1 + 2 * margin / width, 1 + 2 * margin / height)
    appearance = dict(transform=figure.transFigure, fill=False, linewidth=linewidth,
                      clip_on=False, zorder=10000)
    if normalized or overlay:
        from matplotlib import rcParams
        # Fit a whole number of repeats to the frame's perimeter in points.
        period = 2 * (width + height + 4 * margin) * 72 / NORMALIZED_DASH_COUNT
        if rcParams["lines.scale_dashes"]:
            period /= linewidth
        yellow = period * NORMALIZED_YELLOW_FRACTION
        primary = period - yellow
        stroke = "#FF0000" if normalized else "#0000FF"
        # Complementary dashes keep yellow from darkening over the primary stroke.
        appearance.update(alpha=.5, capstyle="butt", snap=False)
        patches = [
            Rectangle(*bounds, edgecolor=stroke, linestyle=(primary / 2, (primary, yellow)), **appearance),
            Rectangle(*bounds, edgecolor="#FFFF00", linestyle=(yellow + primary / 2, (yellow, primary)), **appearance),
        ]
    else:
        patches = [Rectangle(*bounds, edgecolor=color, **appearance)]
    try:
        for patch in patches:
            figure.add_artist(patch)
        yield
    finally:
        for patch in patches:
            if patch.figure is not None:
                patch.remove()
