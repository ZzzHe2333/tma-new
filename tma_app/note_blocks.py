"""Self-contained advanced annotations. No external resources on session load."""
import io


def decode_picture(png):
    """Check the pixels as well as the PNG container, before replaying a note."""
    if not isinstance(png, str) or not png or len(png) > 8_000_000:
        return None
    from .company_profile import logo_bytes
    from PIL import Image
    try:
        raw = logo_bytes({'logo': png})
        if raw:
            with Image.open(io.BytesIO(raw)) as image:
                if max(image.size) <= 1024:
                    return image.convert('RGBA')
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        pass
    return None


def validate(block):
    if not isinstance(block, dict) or type(block.get('width')) is not int or not 30 <= block['width'] <= 1600:
        raise ValueError('批注宽度无效')
    if block.get('type') == 'image':
        if decode_picture(block.get('png')) is not None:
            return
        raise ValueError('批注图片无效')
    cells = block.get('cells')
    if (block.get('type') != 'table' or type(block.get('header')) is not bool
            or type(block.get('lines')) is not bool or not isinstance(cells, list)
            or not 1 <= len(cells) <= 500 or not isinstance(cells[0], list)
            or not 1 <= len(cells[0]) <= 32
            or any(not isinstance(row, list) or len(row) != len(cells[0])
                   or any(not isinstance(s, str) or len(s) > 4096 for s in row) for row in cells)):
        raise ValueError('批注表格无效')


def read_table(cancelled, samples, selected):
    from . import overlay_data as data
    cells = [list(data.HEADERS)]
    warnings = []
    for sample in samples:
        if cancelled.is_set():
            return
        row = dict(sample)
        auto = row['key'] not in selected
        particle = row['particle']
        try:
            result = data.read_row(cancelled, row, auto)
            if result is None:
                return
            values, found, notes, _, _ = result
            row.update(values)
            if auto:
                particle = found
            issues = [*notes, particle.get('warning')]
        except (OSError, ValueError, ArithmeticError) as exc:
            issues = [str(exc)]
        row.update({k:particle.get(k) for k in ('D50','SPAN')})
        cells.append(['' if row.get(k) is None else str(row[k]) for k in data.KEYS])
        warnings.append(' '.join(filter(None, issues)))
    return cells, warnings
