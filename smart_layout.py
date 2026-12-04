"""Content-preserving, font-aware paragraph layout for original and AI text.

The returned text contains real paragraph breaks but never virtual indentation.
No network, user settings, or task files are read or written here.
"""
from __future__ import annotations

import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

try:
    import regex as _regex
except ImportError:  # The fallback still keeps combining marks and emoji joiners together.
    _regex = None


DEFAULT_SETTINGS = {
    "enabled": True,
    "columns": 17,
    "prefix_lines": 0,  # zero means all cleaned input lines
    "font": "微软雅黑",
    "virtual_indent": 2,
    "pair_fill": True,
}

FONT_FILES = {
    "微软雅黑": ("Microsoft YaHei", ("msyh.ttc", "msyh.ttf")),
    "黑体": ("SimHei", ("simhei.ttf",)),
    "宋体": ("SimSun", ("simsun.ttc", "simsun.ttf")),
    "楷体": ("KaiTi", ("simkai.ttf",)),
    "思源黑体": ("Source Han Sans SC", ("SourceHanSansSC-Regular.otf", "SourceHanSansSC-Regular.ttf", "NotoSansCJK-Regular.ttc")),
    "阿里巴巴普惠体": ("Alibaba PuHuiTi", ("AlibabaPuHuiTi-3-55-Regular.ttf", "Alibaba-PuHuiTi-Regular.ttf")),
    "霞鹜文楷": ("LXGW WenKai", ("LXGWWenKai-Regular.ttf", "LXGWWenKai-Regular.otf")),
    "方正黑体": ("FZHei-B01S", ("FZHTK.TTF", "FZHei-B01S.ttf")),
    "方正楷体": ("FZKai-Z03S", ("FZKTK.TTF", "FZKai-Z03S.ttf")),
}

_PAIRS = {"“": "”", "‘": "’", "「": "」", "『": "』", "【": "】", "（": "）", "(": ")", "[": "]", "《": "》", "〈": "〉"}
_QUOTE_OPEN = frozenset("“‘「『")
_CLOSING = frozenset("，。！？；：、）》】」』〉”’!?.,;:）]％%")
_OPENING = frozenset(_PAIRS)
_BREAKS = frozenset("，。！？；：、!?;:,")
_STRONG = frozenset("。！？!?")
_TRANSITIONS = ("可第二天", "可是第二天", "第二天", "再睁眼", "下一秒", "与此同时", "然而", "突然", "直到", "后来")
_LEADING_INDENT = " \t\u3000\u00a0"


class LayoutCancelled(Exception):
    """An on-demand preview was closed or timed out."""


def _check_cancel(cancel_check: Callable[[], bool] | None) -> None:
    if cancel_check is not None and cancel_check():
        raise LayoutCancelled()


def normalize_settings(value: Any = None) -> dict[str, Any]:
    value = value if isinstance(value, dict) else {}
    result = dict(DEFAULT_SETTINGS)
    result.update(value)
    try:
        result["columns"] = max(6, min(int(result.get("columns") or 17), 80))
    except (TypeError, ValueError):
        result["columns"] = 17
    try:
        result["prefix_lines"] = max(0, min(int(result.get("prefix_lines") or 0), 200000))
    except (TypeError, ValueError):
        result["prefix_lines"] = 0
    # This is a simulated two-character indent, never saved in the text.
    result["virtual_indent"] = 2
    result["enabled"] = result.get("enabled", True) is not False
    result["pair_fill"] = result.get("pair_fill", True) is not False
    name = str(result.get("font") or "微软雅黑").strip()
    result["font"] = name if name in FONT_FILES else "微软雅黑"
    return result


def basic_clean_lines(text: Any) -> list[str]:
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = []
    for line in value.split("\n"):
        line = line.lstrip(_LEADING_INDENT)
        if line.strip():
            cleaned.append(line)
    return cleaned


def _font_directories() -> tuple[Path, ...]:
    windows = Path(os.environ.get("WINDIR") or "C:/Windows") / "Fonts"
    local = Path(os.environ.get("LOCALAPPDATA") or "") / "Microsoft" / "Windows" / "Fonts"
    return windows, local


@lru_cache(maxsize=32)
def font_info(name: str) -> tuple[str, str, bool]:
    name = name if name in FONT_FILES else "微软雅黑"
    family, names = FONT_FILES[name]
    for folder in _font_directories():
        for filename in names:
            path = folder / filename
            if path.is_file():
                return name, str(path), True
    if name != "微软雅黑":
        fallback_name, path, available = font_info("微软雅黑")
        return fallback_name, path, False
    return name, "", False


def available_fonts() -> list[dict[str, Any]]:
    return [
        {"name": name, "css_family": details[0], "available": font_info(name)[2]}
        for name, details in FONT_FILES.items()
    ]


@lru_cache(maxsize=32)
def _load_font(path: str) -> Any:
    if not path:
        return None
    try:
        from PIL import ImageFont
        return ImageFont.truetype(path, 40)
    except (ImportError, OSError, ValueError):
        return None


@lru_cache(maxsize=32768)
def _glyph_width(path: str, value: str) -> float:
    font = _load_font(path)
    if font is not None:
        try:
            unit = float(font.getlength("中")) or 40.0
            measured = float(font.getlength(value)) / unit
            if measured > 0:
                return measured
        except (AttributeError, OSError, ValueError):
            pass
    return sum(0.5 if ord(char) < 128 else (0 if unicodedata.combining(char) else 1.0) for char in value)


def _clusters(text: str) -> list[str]:
    if _regex is not None:
        return _regex.findall(r"\X", text)
    out: list[str] = []
    for char in text:
        if out and (unicodedata.combining(char) or char in {"\ufe0e", "\ufe0f", "\u200d"} or out[-1].endswith("\u200d")):
            out[-1] += char
        else:
            out.append(char)
    return out


def _ranges(parts: list[str], cancel_check: Callable[[], bool] | None = None) -> list[tuple[int, int, str, str, bool]]:
    """Mark paired/unpaired spans so we never split inside uncertain brackets."""
    stack: list[tuple[str, int]] = []
    ranges: list[tuple[int, int, str, str, bool]] = []
    for index, char in enumerate(parts):
        if cancel_check is not None and index % 4096 == 0:
            _check_cancel(cancel_check)
        if char in _PAIRS:
            stack.append((char, index))
        elif stack and char == _PAIRS[stack[-1][0]]:
            left, start = stack.pop()
            ranges.append((start, index, left, char, True))
    for left, start in stack:
        ranges.append((start, len(parts), left, _PAIRS[left], False))
    return ranges


def _overlaps_token(parts: list[str], index: int) -> bool:
    if parts[index] not in {".", ",", ":", ";", "!", "?"}:
        return False
    left = parts[index - 1] if index else ""
    right = parts[index + 1] if index + 1 < len(parts) else ""
    if left and right and left.isascii() and right.isascii() and left.isalnum() and right.isalnum():
        return True
    # Keep URLs and email addresses intact. The bounded scan avoids a long
    # ASCII token turning many punctuation checks into quadratic work.
    start, end = index, index + 1
    while start > max(0, index - 200) and parts[start - 1].isascii() and not parts[start - 1].isspace():
        start -= 1
    while end < min(len(parts), index + 201) and parts[end].isascii() and not parts[end].isspace():
        end += 1
    token = "".join(parts[start:end]).lower()
    return "://" in token or "@" in token or token.startswith("www.")


def _width(parts: list[str], path: str) -> float:
    return sum(_glyph_width(path, part) for part in parts)


def _span_states(length: int, spans: list[tuple[int, int, str, str, bool]], cancel_check: Callable[[], bool] | None = None) -> list[tuple[int, tuple[int, int, str, str, bool] | None]]:
    """Precompute active bracket spans once, avoiding a scan per candidate."""
    starts: dict[int, list[tuple[int, int, str, str, bool]]] = {}
    ends: dict[int, list[tuple[int, int, str, str, bool]]] = {}
    for index, span in enumerate(spans):
        if cancel_check is not None and index % 4096 == 0:
            _check_cancel(cancel_check)
        starts.setdefault(span[0] + 1, []).append(span)
        ends.setdefault(span[1] + 1, []).append(span)
    active: dict[int, tuple[int, int, str, str, bool]] = {}
    states: list[tuple[int, tuple[int, int, str, str, bool] | None]] = []
    for boundary in range(length + 1):
        if cancel_check is not None and boundary % 4096 == 0:
            _check_cancel(cancel_check)
        for span in ends.get(boundary, ()):
            active.pop(span[0], None)
        for span in starts.get(boundary, ()):
            active[span[0]] = span
        states.append((len(active), next(iter(active.values())) if len(active) == 1 else None))
    return states


def _closing_cluster(part: str) -> bool:
    return bool(part and part[0] in _CLOSING and all(unicodedata.combining(char) or char in {"\ufe0e", "\ufe0f"} for char in part[1:]))


def _only_closing_punctuation(text: str) -> bool:
    parts = [part for part in _clusters(text) if not part.isspace()]
    return bool(parts) and all(_closing_cluster(part) for part in parts)


class _ReadingState:
    """Incrementally simulate the target reader, without changing its text."""

    def __init__(self, settings: dict[str, Any], path: str) -> None:
        self.columns = float(settings["columns"])
        self.indent = float(settings["virtual_indent"])
        self.path = path
        self.first = True
        self.width = 0.0
        self.started = False
        self.row_text = False
        self.row_closing = False
        self.earlier_text = False
        self.closed_orphans = 0
        self.orphan_boundary_seen = False
        self.seen = 0

    def clone(self) -> "_ReadingState":
        other = object.__new__(_ReadingState)
        other.__dict__ = self.__dict__.copy()
        return other

    def _finish_row(self) -> None:
        if self.earlier_text and self.row_closing and not self.row_text:
            self.closed_orphans += 1
        self.earlier_text = self.earlier_text or self.row_text
        self.first = False
        self.width = 0.0
        self.started = False
        self.row_text = False
        self.row_closing = False

    def append(self, text: str, cancel_check: Callable[[], bool] | None = None) -> None:
        for part in _clusters(text):
            if cancel_check is not None and self.seen % 4096 == 0:
                _check_cancel(cancel_check)
            self.seen += 1
            limit = max(1.0, self.columns - self.indent if self.first else self.columns)
            measured = _glyph_width(self.path, part)
            if self.started and self.width + measured > limit + 0.001:
                self._finish_row()
            self.started = True
            self.width += measured
            if part.isspace():
                continue
            if _closing_cluster(part):
                self.row_closing = True
            else:
                self.row_text = True
            if self.trailing_orphan():
                # A later character may fill this display row.  Remember the
                # boundary so another pass cannot undo a useful prior merge.
                self.orphan_boundary_seen = True

    def has_text(self) -> bool:
        return self.earlier_text or self.row_text

    def trailing_orphan(self) -> bool:
        return self.earlier_text and self.row_closing and not self.row_text

    def orphan_count(self) -> int:
        return self.closed_orphans + int(self.trailing_orphan())


def _safe_merge_boundary(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left.endswith("\u200d") or right.startswith("\u200d") or unicodedata.combining(right[0]):
        return False
    if right.startswith(_TRANSITIONS) or right.startswith(tuple(_OPENING)):
        return False
    if re.match(r"^第[0-9０-９一二三四五六七八九十百千万零〇两]{1,12}[章节卷回部篇]", right):
        return False
    if left.rstrip().endswith(tuple("”’」』】》")) and not _only_closing_punctuation(right):
        return False
    return True


def _split_line(text: str, settings: dict[str, Any], path: str, cancel_check: Callable[[], bool] | None = None) -> tuple[list[str], int]:
    parts = _clusters(text)
    _check_cancel(cancel_check)
    if not parts:
        return [text], 0
    prefix = [0.0]
    for index, part in enumerate(parts):
        if cancel_check is not None and index % 4096 == 0:
            _check_cancel(cancel_check)
        prefix.append(prefix[-1] + _glyph_width(path, part))
    span_states = _span_states(len(parts), _ranges(parts, cancel_check), cancel_check)
    columns = float(settings["columns"])
    capacity = max(1.0, columns - settings["virtual_indent"])
    start = 0
    reopened = ""
    result: list[str] = []
    inserted_pairs = 0
    while start < len(parts):
        _check_cancel(cancel_check)
        total = prefix[-1] - prefix[start] + _width(_clusters(reopened), path)
        if total <= capacity + 0.001:
            result.append(reopened + "".join(parts[start:]))
            break
        orphan = 0 < total - capacity <= 3.0
        best: tuple[float, int, str, str] | None = None
        index = start
        # Bound each candidate window. Long punctuation-free text is left as
        # a paragraph and wraps visually without an expensive repeated scan.
        while index < len(parts) and prefix[index + 1] - prefix[start] <= capacity + columns * 3:
            char = parts[index]
            if char not in _BREAKS or _overlaps_token(parts, index):
                index += 1
                continue
            end = index + 1
            while end < len(parts) and parts[end] in _CLOSING and parts[end] not in _BREAKS:
                end += 1
            if end >= len(parts) or end - start < 4 or len(parts) - end < 4:
                index += 1
                continue
            active_count, active_span = span_states[end]
            close, reopen = "", ""
            if active_count:
                if active_count != 1 or active_span is None or active_span[2] not in _QUOTE_OPEN or not active_span[4] or not settings["pair_fill"]:
                    index += 1
                    continue
                close, reopen = active_span[3], active_span[2]
            measured = prefix[end] - prefix[start] + _width(_clusters(reopened + close), path)
            nearest = min(abs(measured - (capacity + columns * step)) for step in range(4))
            after = "".join(parts[end : min(len(parts), end + 8)])
            transition = char in _STRONG and after.startswith(_TRANSITIONS)
            if nearest > 3.0 and not transition and not orphan:
                index += 1
                continue
            score = max(0.0, 10.0 - 2.0 * nearest)
            if char in _STRONG:
                score += 2.0
            elif char in "：:":
                score += 1.0
            if transition:
                score += 14.0
            if orphan:
                score += 10.0
            if close:
                score -= 5.0
            if measured > capacity + 0.5 and measured < capacity + columns - 3:
                score -= 3.0
            if best is None or score > best[0]:
                best = (score, end, close, reopen)
            index += 1
        if best is None or best[0] < 4.0:
            result.append(reopened + "".join(parts[start:]))
            break
        _score, end, close, next_open = best
        result.append(reopened + "".join(parts[start:end]) + close)
        if close:
            inserted_pairs += 1
        start = end
        reopened = next_open
    return result, inserted_pairs


def _wrap_visual(text: str, settings: dict[str, Any], path: str) -> list[dict[str, Any]]:
    parts = _clusters(text)
    if not parts:
        return [{"text": "", "indent": 0}]
    out: list[dict[str, Any]] = []
    start = 0
    while start < len(parts):
        indent = settings["virtual_indent"] if start == 0 else 0
        limit = max(1.0, settings["columns"] - indent)
        end, width = start, 0.0
        while end < len(parts):
            next_width = _glyph_width(path, parts[end])
            if end > start and width + next_width > limit + 0.001:
                break
            width += next_width
            end += 1
        # Use the same conservative wrap as the processing decision.  Moving
        # punctuation only in a preview would hide a real isolated-mark risk.
        end = max(start + 1, end)
        out.append({"text": "".join(parts[start:end]), "indent": indent})
        start = end
    return out


def format_document(text: Any, settings: Any = None, *, preview_limit: int = 300, cancel_check: Callable[[], bool] | None = None) -> dict[str, Any]:
    _check_cancel(cancel_check)
    cfg = normalize_settings(settings)
    cleaned = basic_clean_lines(text)
    count = min(len(cleaned), cfg["prefix_lines"] or len(cleaned)) if cfg["enabled"] else 0
    selected, tail = cleaned[:count], cleaned[count:]
    used_font, path, exact_font = font_info(cfg["font"])
    groups: list[tuple[str, bool, int, bool]] = []
    merges = 0
    index = 0
    while index < len(selected):
        if cancel_check is not None and index % 64 == 0:
            _check_cancel(cancel_check)
        parts = [selected[index]]
        state = _ReadingState(cfg, path)
        state.append(parts[0], cancel_check)
        merged = False
        while index + 1 < len(selected):
            next_line = selected[index + 1]
            detached_punctuation = state.has_text() and _only_closing_punctuation(next_line)
            if not state.trailing_orphan() and not detached_punctuation:
                break
            if not _safe_merge_boundary(parts[-1], next_line):
                break
            candidate = state.clone()
            candidate.append(next_line, cancel_check)
            # Once an isolated row is closed, later text cannot repair it.
            # Keep the original boundary instead of making another bad row.
            if candidate.closed_orphans > state.closed_orphans:
                break
            parts.append(next_line)
            state = candidate
            index += 1
            merges += 1
            merged = True
        group = "".join(parts)
        groups.append((group, merged, state.orphan_count(), state.orphan_boundary_seen))
        index += 1
    formatted: list[str] = []
    inserted_pairs = 0
    splits = 0
    unresolved_orphans = 0
    for group, merged, orphan_count, orphan_boundary_seen in groups:
        _check_cancel(cancel_check)
        if merged or orphan_count or orphan_boundary_seen or _only_closing_punctuation(group):
            formatted.append(group)
            unresolved_orphans += orphan_count + int(_only_closing_punctuation(group))
            continue
        segments, pairs = _split_line(group, cfg, path, cancel_check)
        if len(segments) > 1:
            for segment in segments:
                state = _ReadingState(cfg, path)
                state.append(segment, cancel_check)
                if state.orphan_count() or _only_closing_punctuation(segment):
                    # Never let an unrelated split recreate the problem, or
                    # undo a previously merged paragraph on the next pass.
                    segments, pairs = [group], 0
                    break
        formatted.extend(segments)
        inserted_pairs += pairs
        splits += max(0, len(segments) - 1)
    if groups and tail and _only_closing_punctuation(tail[0]) and not _only_closing_punctuation(groups[-1][0]):
        # The mark itself lies beyond the selected input range.  Report it,
        # but never pull that unselected paragraph into the processed text.
        unresolved_orphans += 1
    output = formatted + tail
    # Every original non-whitespace character must survive in order. The only
    # allowed additional characters are explicitly introduced quote pairs.
    before, after = "".join(cleaned), "".join(output)
    pos, extras = 0, []
    for index, char in enumerate(after):
        if cancel_check is not None and index % 8192 == 0:
            _check_cancel(cancel_check)
        if pos < len(before) and char == before[pos]:
            pos += 1
        else:
            extras.append(char)
    if pos != len(before) or len(extras) != inserted_pairs * 2 or any(char not in _QUOTE_OPEN and char not in _PAIRS.values() for char in extras):
        raise ValueError("排版核对未通过，已保留原内容")
    visual: list[dict[str, Any]] = []
    truncated = bool(output) and preview_limit <= 0
    for paragraph in output if preview_limit > 0 else ():
        _check_cancel(cancel_check)
        for row in _wrap_visual(paragraph, cfg, path):
            if len(visual) >= max(0, preview_limit):
                truncated = True
                break
            visual.append(row)
        if truncated:
            break
    return {
        "text": "\n".join(output),
        "cleaned_lines": len(cleaned),
        "processed_lines": count,
        "untouched_lines": len(tail),
        "merged": merges,
        "split": splits,
        "added_pairs": inserted_pairs,
        "unresolved_orphans": unresolved_orphans,
        "font_requested": cfg["font"],
        "font_used": used_font,
        "font_available": exact_font,
        "font_css": FONT_FILES[used_font][0],
        "visual_lines": visual,
        "visual_truncated": truncated,
        "settings": cfg,
    }
