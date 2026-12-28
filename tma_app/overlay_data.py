"""Values for one overlay, in document order. Particle choices belong to the overlay."""
import csv
from io import BytesIO, StringIO
from pathlib import Path


HEADERS = ('文件名', 'D50 (µm)', 'SPAN', 'T1 (°C)', 'T2 (°C)', 'M (mg)', 'H (µm)', 'TMA (kg/m³)')
KEYS = ('name', 'D50', 'SPAN', 'T1', 'T2', 'M', 'H', 'TMA')


def experiment_number(name, filename):
    from .sample_identity import recognize_sample
    identities = [item for text in (name, filename) if (item := recognize_sample(text))]
    codes = {item.canonical for item in identities if item.kind == 'experiment'}
    if len(codes) == 1 and all(item.kind == 'experiment' for item in identities):
        return codes.pop()
    return ''


def particle_values(path, record):
    from .single_report import particle_metric_text, validate_particle_curve
    try:
        valid = validate_particle_curve(record.points)
        pairs = tuple((p.size, 100 * p.freq_ratio) for p in record.points if p.freq_ratio is not None) if valid else ()
        warning = '' if len(pairs) >= 2 else '没有足够的微分分布数据'
    except ValueError as exc:
        pairs, warning = (), str(exc)
    return dict(D50=particle_metric_text(record.d50), SPAN=particle_metric_text(record.span),
                points=pairs if len(pairs) >= 2 else (), path=str(path), warning=warning,
                label=' · '.join(filter(None, (record.sample_name or record.sample_no,
                                             str(record.record_id or ''), record.measurement_time))))


def read_row(cancelled, sample, auto_particle):
    from .batch_analysis import calculate_file, calculate_points, display_value
    from .mass_lookup import lookup_record
    from .mass_normalization import match_mass_mg
    from .path_settings import mass_source, particle_folder
    from .report_internal_core import calc_tma_from_m_h
    values, notes = {}, []
    # The source file may have been replaced, moved or expired from the
    # WebDAV cache since it was opened. Use the acquisition behind the plot.
    dataset = sample.get('dataset')
    if dataset is None:
        calculation = calculate_file(sample['path'], cancelled=cancelled)
    else:
        from .dimension_units import dimension_index
        from .general_units import conversion
        try:
            ti, yi = dataset.temperature_index, dimension_index(dataset)
            if ti is None or yi is None:
                raise ValueError('样品缺少温度或尺寸信号')
            unit = dataset.signals[ti].unit.strip().replace('℃', '°C')
            scale, offset, _ = conversion(unit, '°C', 'temperature')
            xs = dataset.values[:, ti].astype(float, copy=False) * scale + offset
            ys = dataset.values[:, yi].astype(float, copy=False)
            if dataset.signals[yi].unit.strip() == 'mm':
                ys = ys * 1000.
            from .t1_t2_h import detector_input
            calculation = calculate_points(*detector_input(dataset, xs, ys), cancelled=cancelled)
        except (ValueError, KeyError, ArithmeticError) as exc:
            calculation = {'error': str(exc)}
    for key in ('T1', 'T2', 'H'):
        values[key] = display_value(calculation, key)
    if calculation.get('error'):
        notes.append(calculation['error'])
    if cancelled.is_set():
        return
    source, mass_file, mass = None, '', None
    try:
        source = mass_source()
        match = lookup_record(Path(sample['path']).name, source=source)
        mass_file = match.source
        mass = match_mass_mg(match)
        mass_warning = match.message
    except (OSError, ValueError) as exc:
        mass_warning = f'称量配置未能读取：{exc}'
    # A manually corrected weighing on this overlay takes precedence over
    # the lookup table. H here is the raw height, so use the original mass.
    if sample.get('normalization_mass') is not None:
        mass = sample['normalization_mass']
    elif mass is None:
        mass = sample['known_mass']
    if mass is not None:
        values['M'] = f'{mass:.4f}'
        if values['H'] and float(values['H']) > 0:
            values['TMA'] = f"{calc_tma_from_m_h(mass, float(values['H'])):.3f}"
    else:
        notes.append(mass_warning or '未匹配到称量数据')
    particle = {}
    number = experiment_number(sample['sample_name'], sample['name']) if auto_particle else ''
    if auto_particle and not number:
        from .sample_identity import local_rules
        if not local_rules():
            particle = dict(warning='未配置本机样品编号规则，请手动选择粒径记录。')
    if number and auto_particle and not cancelled.is_set():
        from .particle_recommendation import recommend
        try:
            data = recommend(number, particle_folder(), cancelled=cancelled)
            if data:
                index = data['selected_index']
                if index is None:
                    particle = dict(path=data['file'], warning='多个匹配记录，请手动选择')
                else:
                    particle = particle_values(data['file'], data['records'][index])
        except (OSError, ValueError) as exc:
            particle = dict(warning=str(exc))
    return values, particle, notes, source, mass_file


def read_particle_summary(cancelled, path):
    from .single_report import read_particle
    result = read_particle(path)
    if not cancelled.is_set():
        return dict(**result['fields'], points=(), path=path, label=Path(path).name,
                    warning=result['warning'] or '此来源仅提供指标，没有微分曲线')


def clipboard_text(rows):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer, delimiter='\t', lineterminator='\r\n')
    writer.writerow(HEADERS)
    writer.writerows([row.get(key, '') for key in KEYS] for row in rows)
    return buffer.getvalue()


def write_workbook(rows, stream):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    book = Workbook()
    try:
        sheet = book.active
        sheet.title = '叠图样品数据'
        sheet.append(HEADERS)
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for row in rows:
            sheet.append([row['name'], *(float(row[k]) if row.get(k) not in ('', None) else None for k in KEYS[1:])])
            sheet.cell(sheet.max_row, 1).data_type = 's'
        sheet.freeze_panes = 'B2'
        sheet.column_dimensions['A'].width = 32
        for col in 'BCDEFGH':
            sheet.column_dimensions[col].width = 16
        book.save(stream)
    finally:
        book.close()


def write_chart(rows, stream):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.font_manager import FontProperties
    from .batch_analysis import _BATCH_LOCK
    selected = [row for row in rows if row.get('points')]
    if not selected:
        raise ValueError('请先选择含微分分布曲线的 P9M 记录。')
    font = FontProperties(family=['Microsoft YaHei', 'SimHei', 'DejaVu Sans'])
    with _BATCH_LOCK:
        figure = Figure(figsize=(8.4, 4.8), dpi=180, layout='constrained')
        axes = figure.subplots()
        axes.set_xscale('log')
        for row in selected:
            x, y = zip(*row['points'])
            axes.plot(x, y, label=row['name'], linewidth=1.6)
        axes.set_ylim(bottom=0)
        axes.set_xlabel('粒径 (µm)', fontproperties=font)
        axes.set_ylabel('微分分布 (%)', fontproperties=font)
        axes.set_title('粒度分布图', fontproperties=font)
        axes.grid(True, which='both', alpha=.25)
        axes.legend(axes.lines, [r['name'] for r in selected], loc='upper center',
                    bbox_to_anchor=(.5, -.18), ncol=min(3, len(selected)), prop=font)
        FigureCanvasAgg(figure).print_png(stream)


def chart_filename(rows):
    from .path_settings import image_filename
    return image_filename('LJDT', sum(1 for row in rows if row.get('points')), 'png')


def preview_chart(cancelled, rows):
    if not cancelled.is_set():
        with BytesIO() as stream:
            write_chart(rows, stream)
            return stream.getvalue()


def export_rows(cancelled, rows, filename, chart):
    from tempfile import NamedTemporaryFile
    from .batch_analysis import protect_output, publish_export
    target = Path(filename)
    protect_output(target, rows)
    for row in rows:
        if row.get('particle_file') and Path(row['particle_file']).resolve() == target.resolve():
            raise ValueError('导出文件不能覆盖粒径数据源。')
    if target.suffix.casefold() != ('.png' if chart else '.xlsx'):
        raise ValueError('请选择与导出类型一致的文件扩展名。')
    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, delete=False, suffix=target.suffix) as stream:
            temporary = Path(stream.name)
            (write_chart if chart else write_workbook)(rows, stream)
        if not cancelled.is_set():
            if chart:
                temporary.replace(target)
            else:
                publish_export(temporary, target, rows)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return str(target)


def sample_rows(curves, selections):
    from .mass_normalization import known_mass_mg
    rows = []
    seen = set()
    for curve in curves:
        ds = curve.dataset
        if ds.document_key in seen:
            continue
        seen.add(ds.document_key)
        rows.append(dict(key=ds.document_key, name=ds.path.stem, path=str(ds.path),
                         file=str(ds.path), sample_name=curve.sample_name,
                         dataset=ds, mass_config=None, normalization_mass=curve.mass_normalization_mg,
                         known_mass=curve.mass_normalization_mg or known_mass_mg(curve),
                         particle=selections.get(ds.document_key, {}), notes=[]))
    return rows
