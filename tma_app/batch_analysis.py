"""V14/V234 batch calculations and exports, independent of either GUI."""
from __future__ import annotations

import csv
import hashlib
from io import BytesIO, StringIO
import logging
import math
import os
from pathlib import Path
import tempfile
import threading
from functools import wraps
from collections import OrderedDict
from copy import deepcopy
from weakref import WeakValueDictionary

import numpy as np
from . import piliang_core as original
from .mass_lookup import lookup_record
from .sample_identity import recognize_sample

KEYS = ("T1", "T2", "M", "H")
HEADERS = ("T1 (°C)", "T2 (°C)", "M (mg)", "H (µm)")
LOGGER = logging.getLogger(__name__)
_BATCH_LOCK = threading.RLock()
_CALC_CACHE = OrderedDict()
_FILE_LOCKS = WeakValueDictionary()
_FILE_LOCKS_GUARD = threading.Lock()


def serialized(function):
    """GUI batch jobs and MCP share algorithm/cache/Agg export operations."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        with _BATCH_LOCK:
            return function(*args, **kwargs)
    return wrapped


def history_snapshot(rows):
    """Compact result snapshot for exports/MCP, without acquired arrays."""
    keys = {"id", "batch_id", "batch_label", "imported_at", "file", "name", "T1", "T2", "M", "H",
            "H1", "H2", "error", "warning", "mass_source", "mass_config", "state", "png", "sha256",
            "algorithm", "algorithm_source_sha256", "reader"}
    return [{key: value for key, value in row.items() if key in keys} for row in rows]


def _batch_xy(text):
    native_reader = getattr(original, "extract_batch_xy", None)
    if native_reader is not None:
        return native_reader(text, LOGGER)
    return original.extract_xy_from_file(original.parse_lines(text), LOGGER)[:2]


def calculate_points(xs, ys, *, cancelled=None):
    if len(xs) < 5:
        raise ValueError(f"有效数据点不足（{len(xs)} 行）")
    with _BATCH_LOCK:
        if cancelled is not None and cancelled.is_set():
            raise InterruptedError('已取消读取')
        t1, t2, details = original.detect_T2_T1_super_gradient(xs, ys, LOGGER)
        cache = original.build_curve_cache(xs, ys)
        h1, h2 = (original.interpolate_curve_height(t, cache) for t in (t1, t2))
    if not np.isfinite([t1, t2, h1, h2]).all():
        raise ValueError("算法返回了非有限数值")
    return dict(T1=t1, T2=t2, H=h2-h1, H1=h1, H2=h2, details=details)


def calculate_file(path, *, cancelled=None):
    """Supplied reader/V234 logic; cancellation stops between I/O/numeric stages."""
    def checkpoint():
        if cancelled is not None and cancelled.is_set():
            raise InterruptedError('已取消读取')
    result = dict(file=str(path), name=Path(path).name, T1=None, T2=None, M=None, H=None,
                  error="", warning="", mass_source="", state="计算中", png="")
    try:
        checkpoint()
        from .cloud_storage import resolve_source
        path = resolve_source(path)
        checkpoint()
        result.update(file=str(path), name=path.name)
        identity = os.path.normcase(os.path.abspath(path))
        with _FILE_LOCKS_GUARD:
            file_lock = _FILE_LOCKS.setdefault(identity, threading.Lock())
        with file_lock:
            checkpoint()
            stat = path.stat()
            checkpoint()
            key = (str(path.absolute()), stat.st_mtime_ns, stat.st_size, stat.st_ino, stat.st_ctime_ns,
                   original.ALGORITHM_VERSION, original.ALGORITHM_SHA256)
            with _BATCH_LOCK:
                checkpoint()
                if key in _CALC_CACHE:
                    _CALC_CACHE.move_to_end(key)
                    return deepcopy(_CALC_CACHE[key][1])
            # File reads can wait on a network share. They must not hold the
            # common algorithm/render lock used by other files and reports.
            raw = path.read_bytes()
            checkpoint()
            digest = hashlib.sha256(raw).hexdigest()
            del raw
            checkpoint()
            text, read_meta = original.load_text_prefer_tajm(str(path), LOGGER)
            checkpoint()
            xs, ys = _batch_xy(text)
            checkpoint()
            metrics = calculate_points(xs, ys, cancelled=cancelled)
            checkpoint()
            after = path.stat()
            checkpoint()
            if (after.st_mtime_ns, after.st_size, after.st_ino, after.st_ctime_ns) != key[1:5]:
                raise ValueError('数据文件在计算期间发生变化，请重试')
            result.update(metrics, xs=xs, ys=ys,
                          sha256=digest, algorithm=original.ALGORITHM_VERSION,
                          algorithm_source_sha256=original.ALGORITHM_SHA256, reader=read_meta.get("used"),
                          state="匹配 M…")
            vector_bytes = sum(np.asarray(vector).nbytes * (4 if isinstance(vector, list) else 1) for vector in (xs, ys))
            if vector_bytes <= 32*1024*1024:
                with _BATCH_LOCK:
                    checkpoint()
                    for old in list(_CALC_CACHE):
                        if old[0] == key[0]: _CALC_CACHE.pop(old, None)
                    _CALC_CACHE[key] = (vector_bytes, deepcopy(result))
                    while len(_CALC_CACHE)>8 or sum(size for size, _ in _CALC_CACHE.values())>64*1024*1024:
                        _CALC_CACHE.popitem(last=False)
    except Exception as exc:
        result.update(error=str(exc), state="已取消" if cancelled is not None and cancelled.is_set() else "读取失败")
    return result


def match_mass(result, source):
    """External weighing I/O must not hold the algorithm/Matplotlib lock."""
    result = dict(result)
    if result.get("error"):
        return result
    match = lookup_record(result["name"], source=source)
    mass = match.value
    if mass is not None:
        mass *= 1000 if match.unit == "g" else 1
    if mass is None or not math.isfinite(mass) or mass <= 0:
        result.update(M=None, warning=match.message or "未匹配有效重量", state="M 未匹配")
    else:
        result.update(M=mass, warning="", state="完成")
    result.update(mass_source=match.source, mass_config=source)
    return result


def display_value(row, key):
    value = row.get(key)
    if value is None:
        return ""
    if key in ("T1", "T2"):
        return original.format_plot_temp_c(value)
    if key == "H":
        return original.format_height_um(value)
    return f"{value:.4f}"


def batch_order_key(row):
    """Sort production samples by year, month, day (when present) and sequence."""
    filename = Path(row.get("file") or row.get("name") or "").stem
    sample = recognize_sample(filename)
    if sample and sample.kind in ("production_a", "production_b"):
        day = sample.date.day if sample.date else 0
        return (False, sample.year, sample.month, day, sample.sequence)
    return (True, 0, 0, 0, 0)


def table_text(rows, include_headers=True):
    """Filename and four values, tab-separated for Excel/WPS."""
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, delimiter="\t", lineterminator="\r\n")
    if include_headers:
        writer.writerow(("文件名", *HEADERS))
    for row in rows:
        name = row.get("name") or row.get("file") or ""
        writer.writerow([Path(name).stem, *(display_value(row, key) for key in KEYS)])
    return buffer.getvalue()


def _in_mass_folder(path, rows):
    """A folder lookup can miss, or match a different workbook in that folder."""
    path = Path(path)
    if path.suffix.lower() not in ('.xlsx', '.xls', '.csv', '.cvs'):
        return False
    parent = path.parent.resolve()
    sources = {row.get('mass_config') for row in rows}
    return any(source and not str(source).startswith('cloud://') and
               Path(source).resolve() == parent for source in sources)


def protect_output(path, rows):
    if _in_mass_folder(path, rows) and Path(path).exists():
        raise ValueError("输出不能覆盖称量表目录中的已有表格，请使用新文件名。")
    target = os.path.normcase(str(Path(path).resolve()))
    for row in rows:
        # The weighing reader appends " [sheet]" to XLSX paths. Preserve
        # square brackets in directory and file names when checking collisions.
        origin = str(row.get("mass_source") or "")
        if origin.endswith("]") and " [" in origin:
            origin = origin.rsplit(" [", 1)[0]
        for source in (row.get("file"), row.get("mass_config"), origin):
            if source and os.path.normcase(str(Path(source).resolve())) == target:
                raise ValueError("输出不能覆盖原始数据或称量表")


def _publish_new(temporary, path):
    if os.name == 'nt':
        os.rename(temporary, path)
    else:
        os.link(temporary, path)
        os.unlink(temporary)


def publish_export(temporary, path, rows):
    """Never overwrite a possible weighing source, including one created mid-export."""
    in_mass_folder = _in_mass_folder(path, rows)
    if in_mass_folder or any('mass_config' in row and row['mass_config'] is None for row in rows):
        try:
            _publish_new(temporary, path)
        except FileExistsError:
            if in_mass_folder:
                raise ValueError('输出不能覆盖称量表目录中的已有表格，请使用新文件名。') from None
            raise ValueError('m 路径尚未确认，请使用新文件名导出，以免覆盖原始数据。') from None
    else:
        os.replace(temporary, path)


def write_xlsx(rows, path):
    """Write filenames as text alongside four numeric result columns."""
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.table import Table, TableStyleInfo

    from .cloud_storage import touch_path
    for row in rows: touch_path(row["file"])
    path = Path(path)
    protect_output(path, rows)
    if path.suffix.lower() != '.xlsx':
        raise ValueError('请使用 .xlsx 扩展名导出表格。')
    workbook = Workbook()
    workbook.properties.creator = "ZzzHe"
    workbook.properties.title = "T1 T2 M H · V234"
    sheet = workbook.active
    sheet.title = "批量结果"
    sheet.append(("文件名", *HEADERS))
    for index, row in enumerate(sorted(rows, key=batch_order_key), 2):
        filename = Path(row.get("name") or row["file"]).stem
        sheet.append([filename, *(row.get(key) for key in KEYS)])
        sheet.cell(index, 1).data_type = "s"
        note = f"文件：{row['name']}\n路径：{row['file']}\n算法：V234\n状态：{row['state']}"
        if row.get("mass_source"):
            note += f"\nM 来源：{row['mass_source']}"
        if row.get("error") or row.get("warning"):
            note += "\n" + (row.get("error") or row.get("warning"))
        sheet.cell(index, 1).comment = Comment(note, "ZzzHe")
        for column, key in enumerate(KEYS, 2):
            cell = sheet.cell(index, column)
            cell.alignment = Alignment(horizontal="right")
            if key == "M":
                cell.number_format = "0.0000"
            elif key == "H":
                cell.number_format = "0" if abs(row.get(key) or 0) > 1000 else "0.0"
            else:
                cell.number_format = "0.00"
            if row.get(key) is None:
                cell.fill = PatternFill("solid", fgColor="FFF1E4")
        sheet.row_dimensions[index].height = 23
    for cell in sheet[1]:
        cell.font = Font(name="Microsoft YaHei", bold=True, color="674B7B")
        cell.fill = PatternFill("solid", fgColor="EEE3F7")
    sheet.column_dimensions["A"].width = 34
    for column in "BCDE":
        sheet.column_dimensions[column].width = 23
    sheet.row_dimensions[1].height = 26
    sheet.freeze_panes = "A2"
    if rows:
        table = Table(displayName="TMAResults", ref=f"A1:E{len(rows)+1}")
        table.tableStyleInfo = TableStyleInfo(name="TableStyleLight20", showRowStripes=True)
        sheet.add_table(table)
    descriptor, temporary = tempfile.mkstemp(prefix="tma-batch-", suffix=".xlsx", dir=path.parent)
    os.close(descriptor)
    try:
        workbook.save(temporary)
        publish_export(temporary, path, rows)
    finally:
        workbook.close()
        Path(temporary).unlink(missing_ok=True)
    return str(path.resolve())


def plot_paths(rows, directory, plot_format="png"):
    """Reserve unique names in input order, including same-name/same-file runs."""
    reserved = set()
    if plot_format not in ("png", "svg"):
        raise ValueError("图片格式须为 PNG 或 SVG")
    result = []
    for row in rows:
        stem = Path(row["file"]).stem
        from .path_settings import image_filename
        for _ in range(100):
            candidate = Path(directory) / image_filename(stem, 1, plot_format)
            if os.path.normcase(str(candidate)) not in reserved and not os.path.lexists(candidate):
                break
        else:
            raise FileExistsError("无法分配不重复的图片文件名")
        reserved.add(os.path.normcase(str(candidate)))
        result.append(candidate)
    return result


def write_plot(row, path, *, automatic_name=False):
    """V14 cross/temperature/height layout, with the app's white border and credit."""
    from .cloud_storage import resolve_source
    source_file = resolve_source(row["file"])
    if row.get("error") or row.get("T1") is None:
        raise ValueError("此文件没有可出图的结果")
    if "xs" not in row or "ys" not in row:
        row = dict(row)
        source = source_file
        before = source.stat()
        if hashlib.sha256(source.read_bytes()).hexdigest() != row.get("sha256"):
            raise ValueError("原始文件已变化，请重新导入计算后出图")
        text, _ = original.load_text_prefer_tajm(str(source), LOGGER)
        row["xs"], row["ys"] = _batch_xy(text)
        after = source.stat()
        if (after.st_mtime_ns, after.st_size, after.st_ino, after.st_ctime_ns) != (
                before.st_mtime_ns, before.st_size, before.st_ino, before.st_ctime_ns):
            raise ValueError("原始文件已变化，请重新导入计算后出图")
    path = Path(path)
    protect_output(path, [row])
    plot_format = path.suffix.lower().lstrip(".")
    if plot_format not in ("png", "svg"):
        raise ValueError("图片格式须为 PNG 或 SVG")
    image = _render_plot(row, plot_format)
    descriptor, temporary = tempfile.mkstemp(prefix="tma-plot-", suffix=path.suffix, dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(image)
        if automatic_name:
            while True:
                try:
                    _publish_new(temporary, path)
                    break
                except FileExistsError:
                    path = plot_paths([row], path.parent, plot_format)[0]
                    protect_output(path, [row])
        else:
            publish_export(temporary, path, [row])
    finally:
        Path(temporary).unlink(missing_ok=True)
    return str(path.resolve())


@serialized
def _render_plot(row, plot_format):
    """Serialize Matplotlib access while keeping file I/O outside its lock."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.ticker import MultipleLocator, AutoMinorLocator

    figure = Figure(figsize=(12.8, 7.2), dpi=150, facecolor="white")
    FigureCanvasAgg(figure)
    axis = figure.add_subplot(111)
    axis.plot(row["xs"], row["ys"], color="black", linewidth=.85)
    t1, t2, h1, h2 = (row[key] for key in ("T1", "T2", "H1", "H2"))
    axis.plot([t1, t2], [h1, h2], "+", color="black", ms=15, mew=.9)
    axis.annotate(f"{t1:.2f} °C", (t1, h1), xytext=(0, -20), textcoords="offset points", ha="center")
    axis.annotate(f"{t2:.2f} °C", (t2, h2), xytext=(0, 15), textcoords="offset points", ha="center")
    axis.plot([t1, t2], [h1, h1], color="black", linewidth=.65)
    axis.annotate("", (t2, h2), (t2, h1), arrowprops={"arrowstyle": "<->", "color": "black", "lw": .8})
    axis.annotate(f"{original.format_height_um(abs(row['H']))} µm", (t2, (h1+h2)/2), xytext=(12, 0), textcoords="offset points")
    lo, hi = min(row["ys"]), max(row["ys"])
    span = max(hi-lo, 1)
    axis.set_ylim(lo-span*.15, hi+span*.2)
    axis.set_xlim(min(0., min(row["xs"])), max(300., max(row["xs"])))
    axis.xaxis.set_major_locator(MultipleLocator(50))
    axis.xaxis.set_minor_locator(MultipleLocator(10))
    axis.yaxis.set_minor_locator(AutoMinorLocator())
    axis.grid(which="major", color="#e6e0e9", linestyle="--", lw=.4)
    # Batch and MCP exports can run before the first Qt plot chooses its fonts.
    fonts = ["Microsoft YaHei", "SimSun", "DejaVu Sans"]
    axis.set_xlabel("温度(°C)", fontfamily=fonts)
    axis.set_ylabel("尺寸变化(µm)", fontfamily=fonts)
    figure.text(.085, .965, row["name"], ha="left", va="top", fontsize=12, fontfamily=fonts, parse_math=False)
    mass = "未匹配" if row.get("M") is None else f"{row['M']:.2f} mg"
    axis.text(.02, .96, "方法日志：30 ℃ 平衡，施加 0.06 N\n                    20 ℃/min加热至 250 ℃\n称取质量：" + mass,
              transform=axis.transAxes, va="top", fontsize=10, fontfamily=fonts)
    figure.text(.97, .025, "Power By ZzzHe", ha="right", va="bottom", fontsize=10)
    figure.subplots_adjust(left=.085, right=.96, top=.9, bottom=.12)
    try:
        from .export_frame import export_frame, frame_color
        from .sample_identity import recognize_sample
        with export_frame(figure, frame_color([recognize_sample(row['name'])])):
            if plot_format == "svg":
                with BytesIO() as buffer:
                    figure.savefig(buffer, format=plot_format, dpi=150, facecolor="white",
                                   bbox_inches=figure.bbox_inches.padded(.25),
                                   metadata={"Creator": "Power By ZzzHe"})
                    return buffer.getvalue()
            from .image_provenance import render_stamped
            return render_stamped(figure, dpi=150,
                                  metadata={"Software": "ZzzHe TMA Analysis", "Author": "Power By ZzzHe"})
    finally:
        figure.clear()
