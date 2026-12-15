# The batch workflow needs only X and Y. The full parser also constructs
# token spans for text editing. Keep it for every noncanonical data layout.
from cpython.unicode cimport PyUnicode_READ_CHAR
from libc.math cimport isfinite


cdef inline bint _five_column_xy(str line, double* x, double* y):
    """Recognize tab-separated ASCII decimals. Other formats use the full reader."""
    cdef Py_ssize_t pos = 0, end = len(line), start, digits
    cdef int column
    for column in range(5):
        start = pos
        if pos < end and PyUnicode_READ_CHAR(line, pos) in (43, 45):
            pos += 1
        digits = pos
        while pos < end and 48 <= PyUnicode_READ_CHAR(line, pos) <= 57:
            pos += 1
        if pos == digits:
            return False
        if pos < end and PyUnicode_READ_CHAR(line, pos) == 46:
            pos += 1
            digits = pos
            while pos < end and 48 <= PyUnicode_READ_CHAR(line, pos) <= 57:
                pos += 1
            if pos == digits:
                return False
        if pos < end and PyUnicode_READ_CHAR(line, pos) in (69, 101):
            pos += 1
            if pos < end and PyUnicode_READ_CHAR(line, pos) in (43, 45):
                pos += 1
            digits = pos
            while pos < end and 48 <= PyUnicode_READ_CHAR(line, pos) <= 57:
                pos += 1
            if pos == digits:
                return False
        if column == 1:
            x[0] = float(line[start:pos])
        elif column == 2:
            y[0] = float(line[start:pos])
        if column < 4:
            if pos == end or PyUnicode_READ_CHAR(line, pos) != 9:
                return False
            pos += 1
    return pos == end


def extract_batch_xy(text, logger):
    lines = iter(text.splitlines())
    for line in lines:
        if "startofdata" in line.lower():
            break
    else:
        return extract_xy_from_file(parse_lines(text), logger)[:2]

    cdef list xs = [], ys = []
    cdef double x, y
    for line in lines:
        if not _five_column_xy(line, &x, &y):
            break
        if not (-500.0 <= x <= 2000.0 and isfinite(y)):
            break
        xs.append(x)
        ys.append(y)
    else:
        return xs, ys
    return extract_xy_from_file(parse_lines(text), logger)[:2]
