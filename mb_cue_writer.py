"""MusicBrainz release JSON -> CUE metadata writer.

This module is extracted from the notebook so that the notebook only needs to
set parameters and call the functions.

Main entry:
- write_musicbrainz_to_cue(...)

Notes:
- MusicBrainz "date" must be an exact YYYY-MM-DD to be written as REM DATE.
- If the selected DISC track count doesn't match the CUE TRACK count, nothing is written.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import requests

MB_RELEASE_RE = re.compile(r"musicbrainz\.org/release/([0-9a-fA-F-]{36})")


def artist_credit_to_str(artist_credit: Any) -> str:
    """
    MusicBrainz 的 artist-credit 通常是:
    [{"name": "...", "joinphrase": "、", "artist": {...}}, ...]
    """

    if not isinstance(artist_credit, list):
        return "未知艺术家"
    parts: List[str] = []
    for ac in artist_credit:
        if not isinstance(ac, dict):
            continue
        name = ac.get("name") or (ac.get("artist") or {}).get("name") or ""
        join = ac.get("joinphrase") or ""
        parts.append(f"{name}{join}")
    s = "".join(parts).strip()
    return s or "未知艺术家"


def release_url_to_ws_json(url: str) -> str:
    """把 https://musicbrainz.org/release/<MBID>/ 转成 WS/2 JSON URL"""

    m = MB_RELEASE_RE.search(url)
    if not m:
        raise ValueError("不是可识别的 MusicBrainz release 页面 URL（缺少 MBID）")
    mbid = m.group(1)
    # 为了能拿到录音层面的 composer 等关系，尽量把关系 inc 打开。
    # 注意：MusicBrainz 对 inc 的支持会随资源类型不同而略有差异；若你遇到 400/404，建议改用本地 JSON 或减少 inc。
    return (
        f"https://musicbrainz.org/ws/2/release/{mbid}"
        "?inc=aliases+artist-credits+labels+discids+recordings+recording-rels+work-rels+artist-rels&fmt=json"
    )


def load_release_data(source: str, *, timeout: int = 20) -> Dict[str, Any]:
    """加载 MusicBrainz release JSON。

    source 可以是：
    - 本地 json 文件路径
    - release 页面 URL
    - 直接就是 ws/2 的 json URL
    """

    p = Path(source)
    if p.exists() and p.is_file():
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)

    if "musicbrainz.org/release/" in source and "/ws/2/" not in source:
        url = release_url_to_ws_json(source)
    else:
        url = source

    headers = {
        # 推荐格式：AppName/Version (contact@email)
        "User-Agent": "BroMBTool/1.0 (contact: example@example.com)",
        "Accept": "application/json",
    }

    # 友好一点：避免你后面批量跑被限流
    time.sleep(1.05)

    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def extract_track_titles(
    source: str,
    output_file: Optional[str] = None,
    *,
    show_disc_headers: bool = True,
    include_track_artists: bool = False,
    timeout: int = 20,
) -> str:
    data = load_release_data(source, timeout=timeout)

    album_title = data.get("title", "未知专辑")
    album_artist = artist_credit_to_str(data.get("artist-credit"))
    release_date = data.get("date") or "未知日期"

    media_list = data.get("media") or []
    lines: List[str] = []

    if not isinstance(media_list, list) or not media_list:
        lines.append("（未找到 media/tracks，可能是 inc 参数不含 recordings 或数据结构不同）")
    else:
        multi_disc = len(media_list) > 1
        for idx, medium in enumerate(media_list, start=1):
            if not isinstance(medium, dict):
                continue

            disc_no = medium.get("position") or idx
            disc_title = medium.get("title") or ""
            disc_format = medium.get("format") or ""

            tracks = medium.get("tracks") or []
            if show_disc_headers and (multi_disc or disc_title or disc_format):
                header_bits = [f"DISC {disc_no}"]
                if disc_format:
                    header_bits.append(disc_format)
                if disc_title:
                    header_bits.append(disc_title)
                lines.append(" - ".join(header_bits))

            for t in tracks:
                if not isinstance(t, dict):
                    continue
                title = t.get("title") or (t.get("recording") or {}).get("title") or "（无标题）"
                if include_track_artists:
                    t_artist = artist_credit_to_str(
                        t.get("artist-credit")
                        or (t.get("recording") or {}).get("artist-credit")
                    )
                    lines.append(f"{title} — {t_artist}")
                else:
                    lines.append(title)

            if show_disc_headers and (multi_disc or disc_title or disc_format):
                lines.append("")

    lines.append("---")
    lines.append(f"专辑名: {album_title}")
    lines.append(f"艺术家: {album_artist}")
    lines.append(f"发行时间: {release_date}")

    final_text = "\n".join(lines).rstrip() + "\n"

    if output_file:
        Path(output_file).write_text(final_text, encoding="utf-8")
        print(f"已保存到 {output_file}")
    return final_text


# -------------------------
# CUE writer
# -------------------------

TRACK_RE = re.compile(r"^\s*TRACK\s+(\d+)\s+\w+\s*$", re.IGNORECASE)
TITLE_LINE_RE = re.compile(r"^(\s*)TITLE\s+(.+?)\s*$", re.IGNORECASE)
PERFORMER_LINE_RE = re.compile(r"^(\s*)PERFORMER\s+(.+?)\s*$", re.IGNORECASE)
REM_DATE_LINE_RE = re.compile(r"^(\s*)REM\s+DATE\s+(.+?)\s*$", re.IGNORECASE)
REM_COMPOSER_LINE_RE = re.compile(r"^(\s*)REM\s+COMPOSER\s+(.+?)\s*$", re.IGNORECASE)


def _cue_quote(value: str) -> str:
    v = (value or "").replace('"', r'\\"')
    return f'"{v}"'


def _normalize_mb_date(date_str: Optional[str]) -> Optional[str]:
    """仅接受精确到日的 YYYY-MM-DD；否则返回 None。"""

    if not date_str:
        return None
    s = str(date_str).strip()
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else None


def _extract_composers_from_relations(relations: Any) -> List[str]:
    """从 MusicBrainz relations 里抽取 composer（artist）。"""

    if not isinstance(relations, list):
        return []
    names: List[str] = []
    for rel in relations:
        if not isinstance(rel, dict):
            continue
        if (rel.get("type") or "").lower() != "composer":
            continue
        if (rel.get("target-type") or "").lower() != "artist":
            continue
        artist = rel.get("artist") or {}
        name = artist.get("name")
        if name and isinstance(name, str):
            names.append(name.strip())

    uniq: List[str] = []
    seen = set()
    for n in names:
        if n and n not in seen:
            uniq.append(n)
            seen.add(n)
    return uniq


def _choose_medium_interactive(media_list: List[Dict[str, Any]]) -> Dict[str, Any]:
    if len(media_list) == 1:
        return media_list[0]

    options: List[Dict[str, Any]] = []
    print("检测到多 CD/多载体，请选择要写入的 DISC：")
    for idx, m in enumerate(media_list, start=1):
        pos = m.get("position") or idx
        fmt = m.get("format") or ""
        title = m.get("title") or ""
        tracks = m.get("tracks") or []
        count = len(tracks) if isinstance(tracks, list) else 0
        label = f"{pos}"
        extra = " - ".join([x for x in [fmt, title] if x])
        if extra:
            label += f" ({extra})"
        print(f"  {idx}. DISC {label} - tracks: {count}")
        options.append(m)

    while True:
        raw = input(f"请输入序号 1-{len(options)}: ").strip()
        if not raw:
            continue
        if raw.isdigit():
            i = int(raw)
            if 1 <= i <= len(options):
                return options[i - 1]
        print("输入无效，请重试。")


def _get_medium_by_disc(media_list: List[Dict[str, Any]], disc: int) -> Optional[Dict[str, Any]]:
    for idx, m in enumerate(media_list, start=1):
        pos = m.get("position") or idx
        if int(pos) == int(disc):
            return m
    return None


def _cue_find_first_track_idx(lines: List[str]) -> Optional[int]:
    for i, line in enumerate(lines):
        if TRACK_RE.match(line):
            return i
    return None


def _cue_split_track_blocks(lines: List[str]) -> List[Dict[str, Any]]:
    """返回每个 TRACK block 的 start/end(半开区间) 和 track_no。"""

    blocks: List[Dict[str, Any]] = []
    starts: List[tuple[int, int]] = []
    for i, line in enumerate(lines):
        m = TRACK_RE.match(line)
        if m:
            starts.append((i, int(m.group(1))))

    for idx, (start_i, track_no) in enumerate(starts):
        end_i = starts[idx + 1][0] if idx + 1 < len(starts) else len(lines)
        blocks.append({"track_no": track_no, "start": start_i, "end": end_i})
    return blocks


def _cue_upsert_kv(
    lines: List[str],
    *,
    start: int,
    end: int,
    kind: str,
    value: str,
    default_indent: str,
) -> None:
    """在 [start, end) 范围内更新/插入一行键值。

    kind: 'TITLE' | 'PERFORMER' | 'REM DATE' | 'REM COMPOSER'
    """

    kind_upper = kind.upper()
    if kind_upper == "TITLE":
        regex = TITLE_LINE_RE
        new_line = f"{default_indent}TITLE {_cue_quote(value)}"
    elif kind_upper == "PERFORMER":
        regex = PERFORMER_LINE_RE
        new_line = f"{default_indent}PERFORMER {_cue_quote(value)}"
    elif kind_upper == "REM DATE":
        regex = REM_DATE_LINE_RE
        new_line = f"{default_indent}REM DATE {value}"
    elif kind_upper == "REM COMPOSER":
        regex = REM_COMPOSER_LINE_RE
        new_line = f"{default_indent}REM COMPOSER {_cue_quote(value)}"
    else:
        raise ValueError(f"Unsupported kind: {kind}")

    for i in range(start, end):
        m = regex.match(lines[i])
        if m:
            indent = m.group(1) if m.lastindex and m.lastindex >= 1 else default_indent
            if kind_upper == "TITLE":
                lines[i] = f"{indent}TITLE {_cue_quote(value)}"
            elif kind_upper == "PERFORMER":
                lines[i] = f"{indent}PERFORMER {_cue_quote(value)}"
            elif kind_upper == "REM DATE":
                lines[i] = f"{indent}REM DATE {value}"
            else:
                lines[i] = f"{indent}REM COMPOSER {_cue_quote(value)}"
            return

    insert_at = end
    for i in range(start, end):
        if (
            TITLE_LINE_RE.match(lines[i])
            or PERFORMER_LINE_RE.match(lines[i])
            or REM_DATE_LINE_RE.match(lines[i])
            or REM_COMPOSER_LINE_RE.match(lines[i])
        ):
            insert_at = i + 1

    lines.insert(insert_at, new_line)


def _build_mb_track_metadata(
    data: Dict[str, Any],
    *,
    disc: Optional[int] = None,
) -> Dict[str, Any]:
    """返回用于写入 CUE 的结构化信息。"""

    album_title = data.get("title", "未知专辑")
    album_artist = artist_credit_to_str(data.get("artist-credit"))
    release_date_exact = _normalize_mb_date(data.get("date"))

    media_list = data.get("media") or []
    if not isinstance(media_list, list) or not media_list:
        raise ValueError("未找到 media/tracks（请确认 inc 参数包含 recordings 或数据结构是否不同）")

    if disc is not None:
        m = _get_medium_by_disc(media_list, disc)
        if not m:
            available = [(mm.get("position") or i + 1) for i, mm in enumerate(media_list)]
            raise ValueError(f"未找到 DISC {disc}（可用: {available}）")
        medium = m
    else:
        medium = _choose_medium_interactive(media_list) if len(media_list) > 1 else media_list[0]

    tracks = medium.get("tracks") or []
    if not isinstance(tracks, list):
        raise ValueError("medium.tracks 不是列表，无法处理")

    out_tracks: List[Dict[str, str]] = []
    composers_all: List[str] = []

    for t in tracks:
        if not isinstance(t, dict):
            continue
        recording = t.get("recording") or {}
        title = t.get("title") or recording.get("title") or "（无标题）"
        performer = artist_credit_to_str(t.get("artist-credit") or recording.get("artist-credit"))
        if not performer or performer == "未知艺术家":
            performer = album_artist

        composer_names = _extract_composers_from_relations(recording.get("relations"))
        composer = " / ".join(composer_names).strip()
        if composer:
            composers_all.append(composer)

        out_tracks.append({"title": str(title), "performer": str(performer), "composer": str(composer)})

    uniq: List[str] = []
    seen = set()
    for c in composers_all:
        if c and c not in seen:
            uniq.append(c)
            seen.add(c)
    album_composer = uniq[0] if len(uniq) == 1 else ""

    return {
        "album_title": str(album_title),
        "album_artist": str(album_artist),
        "release_date_exact": release_date_exact,
        "album_composer": album_composer,
        "tracks": out_tracks,
        "selected_disc": medium.get("position"),
    }


def write_musicbrainz_to_cue(
    *,
    source: str,
    cue_path: Union[str, Path],
    disc: Optional[int] = None,
    output_path: Optional[Union[str, Path]] = None,
    timeout: int = 20,
) -> Optional[Path]:
    """将 MusicBrainz release 信息写入到 CUE，并保存为 name.cue -> name-fix.cue。

    - 多 CD 时：disc=None 会交互选择。
    - 写入前校验曲目数：CUE 的 TRACK 数必须等于 MusicBrainz 选中 DISC 的曲目数。
    - REM DATE 必须是精确日期 YYYY-MM-DD；否则不写入。
    """

    cue_path = Path(cue_path)
    if not cue_path.exists():
        raise FileNotFoundError(f"CUE 文件不存在: {cue_path}")

    data = load_release_data(source, timeout=timeout)
    mb = _build_mb_track_metadata(data, disc=disc)

    if not mb.get("release_date_exact"):
        print("MusicBrainz 返回的发行日期不是 YYYY-MM-DD（精确到日）。为满足 REM DATE 要求，本次不写入。")
        return None

    raw = cue_path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    had_trailing_newline = raw.endswith("\n")

    track_blocks = _cue_split_track_blocks(lines)
    cue_track_count = len(track_blocks)
    mb_track_count = len(mb["tracks"])
    if cue_track_count != mb_track_count:
        print(f"曲目数不一致：CUE={cue_track_count}，MusicBrainz(DISC)={mb_track_count}；为安全起见不写入。")
        return None

    first_track_idx = _cue_find_first_track_idx(lines)
    if first_track_idx is None:
        print("CUE 中未找到 TRACK 段落；不写入。")
        return None

    global_start, global_end = 0, first_track_idx
    _cue_upsert_kv(lines, start=global_start, end=global_end, kind="TITLE", value=mb["album_title"], default_indent="")
    _cue_upsert_kv(lines, start=global_start, end=global_end, kind="PERFORMER", value=mb["album_artist"], default_indent="")
    _cue_upsert_kv(lines, start=global_start, end=global_end, kind="REM DATE", value=mb["release_date_exact"], default_indent="")

    if mb.get("album_composer"):
        _cue_upsert_kv(
            lines,
            start=global_start,
            end=global_end,
            kind="REM COMPOSER",
            value=mb["album_composer"],
            default_indent="",
        )

    for i, block in enumerate(track_blocks):
        tmeta = mb["tracks"][i]
        start, end = int(block["start"]), int(block["end"])
        _cue_upsert_kv(lines, start=start, end=end, kind="TITLE", value=tmeta["title"], default_indent="  ")
        _cue_upsert_kv(lines, start=start, end=end, kind="PERFORMER", value=tmeta["performer"], default_indent="  ")
        if tmeta.get("composer"):
            _cue_upsert_kv(lines, start=start, end=end, kind="REM COMPOSER", value=tmeta["composer"], default_indent="  ")

    if output_path is None:
        output_path = cue_path.with_name(f"{cue_path.stem}-fix{cue_path.suffix}")
    else:
        output_path = Path(output_path)

    out_text = "\n".join(lines) + ("\n" if had_trailing_newline else "")
    output_path.write_text(out_text, encoding="utf-8")
    print(f"已写入并保存: {output_path}")
    return output_path
