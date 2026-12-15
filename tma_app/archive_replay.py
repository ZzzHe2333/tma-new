"""Replay numerical edits from acquisition rows and saved operation parameters."""
from copy import deepcopy
from dataclasses import replace

import numpy as np


def step(curve, domain, kind, width):
    return dict(kind=kind, domain=domain, width=width, rows=deepcopy(curve.data_indices),
                reset_time=curve.reset_time, units=deepcopy(curve.unit_options),
                sample_size_mm=curve.sample_size_mm, x_index=curve.x_signal_index,
                x_type=curve.x_signal_type, x_width=curve.x_smooth_width, y_type=curve.y_type,
                operations=list(curve.operations))


def process(curve, domain, kind, width):
    from .numerics import process_signal
    x = curve.x_values(domain, canonical=True)
    y = curve.base_y if curve.working is None else curve.working
    rows = curve.active_rows
    if kind in ('smooth', 'derivative') and np.any(np.diff(rows) != 1):
        raise ValueError('请先选择单一连续采集片段再处理信号')
    reset_y = (curve.derived is None and curve.reset_time and curve.y_index == curve.dataset.time_index
               and not any(op == 'normalize' or op.startswith('derivative:') for op in curve.operations))
    origin = curve.time_origin if reset_y else 0.
    processed = process_signal(x, y[rows]-origin, kind, parameter=width)
    if reset_y and kind == 'smooth':
        processed += origin
    output = y.astype(float).copy()
    output[rows] = processed
    return output


def replay(curve, recipe, load_array):
    if recipe is None:
        return None
    if not isinstance(recipe, list) or len(recipe) > 10000:
        raise ValueError('存档操作记录无效')
    output = None
    for action in recipe:
        kind = action['kind']
        if kind == 'archive':
            output = load_array(action['path'], action['entry'], action['digest'])
            continue
        reference = replace(curve, data_indices=action['rows'], data_limit_spec=None,
                            reset_time=action['reset_time'], unit_options=action['units'],
                            sample_size_mm=action['sample_size_mm'], x_signal_index=action['x_index'],
                            x_signal_type=action['x_type'], x_smooth_width=action['x_width'],
                            y_type=action['y_type'], operations=action['operations'], working=output,
                            working_rows=None, smooth_source=None, smooth_source_rows=None,
                            working_recipe=None, smooth_source_recipe=None)
        if kind == 'fit':
            from .data_limits import smoothed_state
            output = smoothed_state(reference, action['domain'], action['width'], use_saved_x=False)['working']
        else:
            output = process(reference, action['domain'], kind, action['width'])
    return curve.base_y.astype(float).copy() if not recipe else output
