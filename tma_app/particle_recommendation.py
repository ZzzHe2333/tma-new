"""Find month-specific particle datasets without scanning entire network drives."""
from datetime import datetime
import os
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit



def sample_date(sample):
    name = Path(unquote(urlsplit(str(sample)).path)).stem.strip()
    # A complete date/run identifier is required; never infer from today's date.
    from .sample_identity import local_rules, parse_identifier
    if not local_rules().get('dated'):
        raise ValueError("未配置本机样品编号规则，请手动选择粒径文件。")
    parsed = parse_identifier(name, "dated")
    if not parsed:
        raise ValueError("样品编号不符合本机规则")
    try:
        date = datetime.strptime(parsed[0], "%Y%m%d").date()
    except ValueError as exc:
        raise ValueError("样品编号中的年月日无效") from exc
    return date


def candidate_files(sample, folder="", *, cancelled=None):
    if not folder or not str(folder).strip():
        raise ValueError("未配置粒径默认文件夹。请在“设置 → 数据路径”中配置，或手动选择粒径文件。")
    date = sample_date(sample)
    configured = Path(os.path.expandvars(os.path.expanduser(folder)))
    roots = [configured]
    # A saved year/range folder (e.g. data/2020-2028) may sit beside the
    # actual monthly datasets; its parent is an explicitly bounded fallback.
    if configured.suffix.lower() == ".p9m": roots = [configured.parent]
    elif re.fullmatch(r"\d{4}(?:[-–至]\d{4})?年?", configured.name): roots.append(configured.parent)
    roots += [base / year for base in list(roots) for year in (str(date.year), f"{date.year}年")]
    names = list(dict.fromkeys([f"{date.year}年{date.month:02d}月份实验.p9m", f"{date.year}年{date.month}月份实验.p9m",
                               f"{date.year}年{date.month:02d}月实验.p9m", f"{date.year}年{date.month}月实验.p9m"]))
    found, seen = [], set()
    def add(path):
        key = os.path.normcase(str(path.absolute()))
        if key not in seen:
            seen.add(key); found.append(str(path.absolute()))
    # Exact known monthly names first; do not enumerate unrelated months.
    for root in roots:
        if cancelled and cancelled.is_set(): return []
        if not root.is_dir(): continue
        for name in names:
            path = root / name
            if path.is_file(): add(path)
        if found: return found
    pattern = re.compile(rf"^{date.year}年0?{date.month}月(?:份)?.*\.p9m$", re.I)
    for root in roots:
        if cancelled and cancelled.is_set(): return []
        if not root.is_dir(): continue
        with os.scandir(root) as entries:
            for entry in entries:
                if cancelled and cancelled.is_set(): return []
                if pattern.fullmatch(entry.name) and entry.is_file(): add(Path(entry.path))
        if found: return found
    return found


def recommend(sample, folder="", *, cancelled=None, progress=None):
    from .single_report import read_particle
    files = candidate_files(sample, folder, cancelled=cancelled)
    if not files:
        date = sample_date(sample)
        raise ValueError(f"未找到 {date.year}年{date.month:02d}月份实验.p9m。请在设置中核对粒径默认目录，或手动选择文件。")
    candidates, errors = [], []
    for file in files:
        if cancelled and cancelled.is_set(): return None
        if progress: progress("正在匹配粒径数据：" + Path(file).name)
        try:
            data = read_particle(file, sample, require_match=True)
            data["recommended_path"] = str(Path(file).absolute())
            if data.get("matched_indices"): candidates.append(data)
        except Exception as exc:
            errors.append(Path(file).name + "：" + str(exc))
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        raise ValueError("多个数据集包含该编号，未自动替换；请手动选择：\n" + "\n".join(row["file"] for row in candidates))
    message = "已找到月份数据集，但未匹配到该样品编号；原有粒径选择保持不变。"
    raise ValueError(message + "\n候选文件：" + "、".join(files) + ("\n" + "\n".join(errors) if errors else ""))
