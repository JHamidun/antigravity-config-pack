#!/usr/bin/env python3
"""Multi-NLE Timeline Exporter for video-montage EDLs.

Exports the exact post-snap, post-merge timeline produced by edl_render.prepare_edl()
to non-linear editors without re-encoding media:
  * --fcpxml <out.fcpxml> : Final Cut Pro / DaVinci Resolve FCPXML 1.10
  * --xmeml  <out.xml>    : Adobe Premiere Pro / DaVinci Resolve FCP7 XML (xmeml v4)
  * --cmx3600 <out.edl>   : Industry-standard CMX 3600 EDL
  * --srt    <out.srt>    : Timeline-mapped SubRip subtitles from range quotes

Attribution:
  Portions of FCPXML 1.10 rational-time frame-grid concepts adapted from
  kajisho5/ffmpeg-skill (Copyright (c) 2026 kajisho5, MIT License), redesigned
  with ElementTree serialization, Windows file:/// URI handling, real ffprobe
  audio channel/timecode probing, 30ms fade keyframes, and FCP7 xmeml v4 linking.

Usage:
  python timeline_export.py edl.json --fcpxml edit.fcpxml --xmeml edit.xml --cmx3600 edit.edl --srt edit.srt
  python timeline_export.py edl.json --snap edit/ --fcpxml resolve.fcpxml --name "Rough Cut v1"
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import math
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

from edl_render import (
    EDLValidationError,
    FADE,
    display_size,
    output_allowed,
    prepare_edl,
    stream_rotation,
    video_stream,
)

_NTSC_RATES: dict[float, Fraction] = {
    23.976: Fraction(24000, 1001),
    29.97: Fraction(30000, 1001),
    47.952: Fraction(48000, 1001),
    59.94: Fraction(60000, 1001),
    119.88: Fraction(120000, 1001),
}

_CYR_TRANSLIT: dict[str, str] = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def exact_rate(fps: int | float) -> Fraction:
    """Convert float/int FPS into exact NLE rational frame rate."""
    fps_f = float(fps)
    for approx, exact in _NTSC_RATES.items():
        if abs(fps_f - approx) < 0.015:
            return exact
    if abs(fps_f - round(fps_f)) < 1e-4:
        return Fraction(max(1, int(round(fps_f))), 1)
    frac = Fraction(fps_f).limit_denominator(1001)
    if frac <= 0:
        raise ValueError(f"Invalid timeline frame rate: {fps!r}")
    return frac


def rate_timebase_ntsc(rate: Fraction) -> tuple[int, bool]:
    """Return (timebase_int, is_ntsc) for FCP7 xmeml and SMPTE timecode."""
    is_ntsc = rate.denominator == 1001
    if is_ntsc:
        tb = int(round(float(rate * 1001) / 1000.0))
        return max(1, tb), True
    return max(1, int(round(float(rate)))), False


def seconds_to_frames(seconds: float, rate: Fraction) -> int:
    """Snap seconds to nearest integer frame index at sequence rate."""
    return int(round(Fraction(max(0.0, float(seconds))).limit_denominator(1_000_000) * rate))


def fmt_fcpxml_frames(frames: int, frame_dur: Fraction) -> str:
    """Format integer frame count as FCPXML rational seconds ('0s' or '{num}/{den}s')."""
    if frames <= 0:
        return "0s"
    num = frames * frame_dur.numerator
    den = frame_dur.denominator
    return f"{num}/{den}s"


def fmt_fcpxml_fraction(seconds_frac: Fraction) -> str:
    """Format arbitrary exact Fraction in seconds as '0s' or '{num}/{den}s'."""
    if seconds_frac <= 0:
        return "0s"
    if seconds_frac.denominator == 1:
        return f"{seconds_frac.numerator}/1s"
    return f"{seconds_frac.numerator}/{seconds_frac.denominator}s"


def parse_stream_fps(vstream: dict | None, fallback: Fraction) -> Fraction:
    if not vstream:
        return fallback
    for field in ("avg_frame_rate", "r_frame_rate"):
        raw = vstream.get(field)
        if isinstance(raw, str) and "/" in raw:
            num_s, den_s = raw.split("/", 1)
            try:
                num_i, den_i = int(num_s), int(den_s)
                if num_i > 0 and den_i > 0:
                    return exact_rate(num_i / den_i)
            except ValueError:
                continue
    return fallback


def parse_timecode_frames(info: dict, rate: Fraction) -> int:
    """Parse tags.timecode (HH:MM:SS:FF or HH:MM:SS;FF) into frame count on `rate`."""
    vs = video_stream(info) or {}
    tc_raw = (vs.get("tags") or {}).get("timecode") or (info.get("format", {}).get("tags") or {}).get("timecode")
    if not tc_raw or not isinstance(tc_raw, str):
        return 0
    m = re.match(r"^\s*(\d{1,2}):(\d{2}):(\d{2})[:;](\d{2})\s*$", tc_raw)
    if not m:
        return 0
    hh, mm, ss, ff = (int(g) for g in m.groups())
    tb, _ = rate_timebase_ntsc(rate)
    return ((hh * 3600 + mm * 60 + ss) * tb) + ff


def audio_stream(info: dict) -> dict | None:
    return next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)


def xmeml_pathurl(src_path: str) -> str:
    """Build Premiere/Resolve-compatible Windows pathurl (file://localhost/C:/... percent-encoded)."""
    uri = pathlib.Path(src_path).resolve().as_uri()
    if uri.startswith("file:///"):
        return "file://localhost/" + uri[len("file:///"):]
    return uri


def ascii_safe_name(name: str) -> str:
    """ASCII-safe clip name for CMX3600 * FROM CLIP NAME comments."""
    out: list[str] = []
    for ch in name:
        low = ch.lower()
        if low in _CYR_TRANSLIT:
            rep = _CYR_TRANSLIT[low]
            out.append(rep.upper() if ch.isupper() and rep else rep)
        elif 32 <= ord(ch) < 127:
            out.append(ch)
        else:
            out.append("_")
    cleaned = "".join(out).strip()
    return cleaned or "CLIP"


def smpte_tc(frames: int, tb: int) -> str:
    frames = max(0, int(frames))
    hh, rem = divmod(frames, tb * 3600)
    mm, rem = divmod(rem, tb * 60)
    ss, ff = divmod(rem, tb)
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000.0)))
    hh, rem = divmod(ms_total, 3_600_000)
    mm, rem = divmod(rem, 60_000)
    ss, ms = divmod(rem, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def _build_timeline_model(prepared: dict, seq_name: str) -> dict:
    rate = exact_rate(prepared["fps"])
    frame_dur = Fraction(1, 1) / rate
    tb, is_ntsc = rate_timebase_ntsc(rate)

    sources: dict[str, str] = prepared["sources"]
    infos: dict[str, dict] = prepared["infos"]
    durs: dict[str, float] = prepared["durs"]
    width: int = prepared["width"]
    height: int = prepared["height"]

    assets: dict[str, dict] = {}
    for key, src_path in sources.items():
        info = infos[key]
        vs = video_stream(info) or {}
        as_ = audio_stream(info)
        coded_w = int(vs.get("width") or width)
        coded_h = int(vs.get("height") or height)
        disp_w, disp_h = display_size(vs) if vs else (width, height)
        rot = stream_rotation(vs) if vs else 0
        src_rate = parse_stream_fps(vs, rate)
        tc_frames = parse_timecode_frames(info, rate)
        media_frames = max(1, int(math.ceil(float(Fraction(durs[key]).limit_denominator(1_000_000) * rate))))
        channels = int(as_.get("channels") or 2) if as_ else 0
        sample_rate = int(as_.get("sample_rate") or 48000) if as_ else 48000
        assets[key] = {
            "key": key,
            "path": str(pathlib.Path(src_path).resolve()),
            "name": pathlib.Path(src_path).name,
            "uri": pathlib.Path(src_path).resolve().as_uri(),
            "pathurl": xmeml_pathurl(src_path),
            "has_video": bool(vs),
            "has_audio": as_ is not None,
            "audio_channels": channels,
            "audio_rate": sample_rate,
            "coded_width": coded_w,
            "coded_height": coded_h,
            "disp_width": disp_w,
            "disp_height": disp_h,
            "rotation": rot,
            "swapped_portrait": (coded_w, coded_h) != (disp_w, disp_h),
            "src_rate": src_rate,
            "tc_start_frames": tc_frames,
            "media_frames": media_frames,
        }

    clips: list[dict] = []
    rec_cursor = 0
    for idx, r in enumerate(prepared["ranges"]):
        src_key = r["source"]
        asset = assets[src_key]
        in_frames = seconds_to_frames(r["start"], rate)
        out_frames = seconds_to_frames(r["end"], rate)
        if out_frames <= in_frames:
            out_frames = in_frames + 1
        if out_frames > asset["media_frames"]:
            out_frames = asset["media_frames"]
            if in_frames >= out_frames:
                in_frames = max(0, out_frames - 1)
        dur_frames = max(1, out_frames - in_frames)
        clips.append({
            "index": idx,
            "source": src_key,
            "asset": asset,
            "in_frames": in_frames,
            "out_frames": in_frames + dur_frames,
            "dur_frames": dur_frames,
            "rec_start_frames": rec_cursor,
            "rec_end_frames": rec_cursor + dur_frames,
            "quote": str(r.get("quote") or "").strip(),
            "reason": str(r.get("reason") or "").strip(),
        })
        rec_cursor += dur_frames

    return {
        "name": seq_name,
        "rate": rate,
        "frame_dur": frame_dur,
        "timebase": tb,
        "ntsc": is_ntsc,
        "width": width,
        "height": height,
        "total_frames": rec_cursor,
        "assets": assets,
        "clips": clips,
    }


def export_fcpxml(tl: dict, out_path: pathlib.Path) -> None:
    """Write DaVinci Resolve / Final Cut Pro FCPXML 1.10 document."""
    frame_dur: Fraction = tl["frame_dur"]
    seq_fd_str = fmt_fcpxml_frames(1, frame_dur)

    root = ET.Element("fcpxml", {"version": "1.10"})
    resources = ET.SubElement(root, "resources")

    format_ids: dict[tuple[int, int, str], str] = {}

    def register_format(w: int, h: int, fd_str: str) -> str:
        fkey = (w, h, fd_str)
        if fkey not in format_ids:
            fid = f"r{len(format_ids) + len(asset_ids) + 1}"
            format_ids[fkey] = fid
            ET.SubElement(resources, "format", {
                "id": fid,
                "name": f"FFVideoFormat{h}p",
                "frameDuration": fd_str,
                "width": str(w),
                "height": str(h),
                "colorSpace": "1-1-1 (Rec. 709)",
            })
        return format_ids[fkey]

    asset_ids: dict[str, tuple[str, str]] = {}
    seq_fmt_id = register_format(tl["width"], tl["height"], seq_fd_str)

    # Register only used assets in deterministic order
    used_keys: list[str] = []
    for c in tl["clips"]:
        if c["source"] not in used_keys:
            used_keys.append(c["source"])

    for skey in used_keys:
        a = tl["assets"][skey]
        a_fd = Fraction(1, 1) / a["src_rate"]
        a_fd_str = fmt_fcpxml_frames(1, a_fd)
        a_fmt_id = register_format(a["disp_width"], a["disp_height"], a_fd_str)
        aid = f"r{len(format_ids) + len(asset_ids) + 1}"
        asset_ids[skey] = (aid, a_fmt_id)

        attrs = {
            "id": aid,
            "name": a["name"],
            "start": fmt_fcpxml_frames(a["tc_start_frames"], frame_dur),
            "duration": fmt_fcpxml_frames(a["media_frames"], frame_dur),
            "hasVideo": "1" if a["has_video"] else "0",
            "hasAudio": "1" if a["has_audio"] else "0",
            "format": a_fmt_id,
        }
        if a["has_audio"]:
            attrs["audioSources"] = "1"
            attrs["audioChannels"] = str(a["audio_channels"])
            attrs["audioRate"] = str(a["audio_rate"])

        asset_el = ET.SubElement(resources, "asset", attrs)
        ET.SubElement(asset_el, "media-rep", {
            "kind": "original-media",
            "src": a["uri"],
        })

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", {"name": tl["name"]})
    project = ET.SubElement(event, "project", {"name": tl["name"]})
    sequence = ET.SubElement(project, "sequence", {
        "format": seq_fmt_id,
        "duration": fmt_fcpxml_frames(tl["total_frames"], frame_dur),
        "tcStart": "0s",
        "tcFormat": "NDF",
        "audioLayout": "stereo",
        "audioRate": "48k",
    })
    spine = ET.SubElement(sequence, "spine")

    fade_frac = Fraction(int(round(FADE * 1000)), 1000)  # 30/1000 = 3/100s

    for c in tl["clips"]:
        a = c["asset"]
        aid, a_fmt_id = asset_ids[c["source"]]
        clip_start_frames = a["tc_start_frames"] + c["in_frames"]
        clip_dur_frames = c["dur_frames"]

        ac_attrs = {
            "ref": aid,
            "offset": fmt_fcpxml_frames(c["rec_start_frames"], frame_dur),
            "name": a["name"],
            "start": fmt_fcpxml_frames(clip_start_frames, frame_dur),
            "duration": fmt_fcpxml_frames(clip_dur_frames, frame_dur),
            "format": a_fmt_id,
            "tcFormat": "NDF",
        }
        if a["has_audio"]:
            ac_attrs["audioRole"] = "dialogue"

        ac = ET.SubElement(spine, "asset-clip", ac_attrs)

        # DTD order inside asset-clip: adjust-conform, adjust-transform, adjust-volume, note
        if (a["disp_width"], a["disp_height"]) != (tl["width"], tl["height"]):
            ET.SubElement(ac, "adjust-conform", {"type": "fit"})

        if a["swapped_portrait"] or (abs(a["rotation"]) % 360 != 0):
            # Preserve portrait orientation metadata explicitly for NLEs that inspect coded dims
            scale_pct = min(
                tl["width"] / max(1, a["disp_width"]),
                tl["height"] / max(1, a["disp_height"]),
            ) * 100.0
            ET.SubElement(ac, "adjust-transform", {
                "position": "0 0",
                "scale": f"{scale_pct / 100.0:.6g} {scale_pct / 100.0:.6g}",
                "rotation": "0",
            })

        if a["has_audio"]:
            clip_start_sec = clip_start_frames * frame_dur
            clip_dur_sec = clip_dur_frames * frame_dur
            eff_fade = min(fade_frac, clip_dur_sec / 4)
            adj_vol = ET.SubElement(ac, "adjust-volume", {"amount": "0dB"})
            if eff_fade > 0:
                param = ET.SubElement(adj_vol, "param", {
                    "name": "amount",
                    "key": "9999/999166631/999166633/1/100/101",
                    "value": "0dB",
                })
                kfa = ET.SubElement(param, "keyframeAnimation")
                t0 = clip_start_sec
                t1 = clip_start_sec + eff_fade
                t2 = clip_start_sec + clip_dur_sec - eff_fade
                t3 = clip_start_sec + clip_dur_sec
                ET.SubElement(kfa, "keyframe", {"time": fmt_fcpxml_fraction(t0), "value": "-96dB"})
                ET.SubElement(kfa, "keyframe", {"time": fmt_fcpxml_fraction(t1), "value": "0dB"})
                if t2 > t1:
                    ET.SubElement(kfa, "keyframe", {"time": fmt_fcpxml_fraction(t2), "value": "0dB"})
                ET.SubElement(kfa, "keyframe", {"time": fmt_fcpxml_fraction(t3), "value": "-96dB"})

        if c["quote"]:
            note_el = ET.SubElement(ac, "note")
            note_el.text = c["quote"]

    ET.indent(root, space="  ")
    xml_body = ET.tostring(root, encoding="unicode")
    full_xml = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + xml_body + "\n"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(full_xml, encoding="utf-8")


def _add_rate_el(parent: ET.Element, tb: int, is_ntsc: bool) -> ET.Element:
    rate_el = ET.SubElement(parent, "rate")
    ET.SubElement(rate_el, "timebase").text = str(tb)
    ET.SubElement(rate_el, "ntsc").text = "TRUE" if is_ntsc else "FALSE"
    return rate_el


def _populate_xmeml_file(file_el: ET.Element, asset: dict, tb: int, is_ntsc: bool) -> None:
    ET.SubElement(file_el, "name").text = asset["name"]
    ET.SubElement(file_el, "pathurl").text = asset["pathurl"]
    _add_rate_el(file_el, tb, is_ntsc)
    ET.SubElement(file_el, "duration").text = str(asset["media_frames"])
    tc_el = ET.SubElement(file_el, "timecode")
    _add_rate_el(tc_el, tb, is_ntsc)
    ET.SubElement(tc_el, "string").text = smpte_tc(asset["tc_start_frames"], tb)
    ET.SubElement(tc_el, "frame").text = str(asset["tc_start_frames"])
    ET.SubElement(tc_el, "displayformat").text = "NDF"

    media_el = ET.SubElement(file_el, "media")
    if asset["has_video"]:
        v_el = ET.SubElement(media_el, "video")
        sc = ET.SubElement(v_el, "samplecharacteristics")
        _add_rate_el(sc, tb, is_ntsc)
        ET.SubElement(sc, "width").text = str(asset["disp_width"])
        ET.SubElement(sc, "height").text = str(asset["disp_height"])
        ET.SubElement(sc, "anamorphic").text = "FALSE"
        ET.SubElement(sc, "pixelaspectratio").text = "square"
        ET.SubElement(sc, "fielddominance").text = "none"
    if asset["has_audio"]:
        a_el = ET.SubElement(media_el, "audio")
        ET.SubElement(a_el, "channelcount").text = str(max(1, asset["audio_channels"]))
        sc = ET.SubElement(a_el, "samplecharacteristics")
        ET.SubElement(sc, "depth").text = "16"
        ET.SubElement(sc, "samplerate").text = str(asset["audio_rate"])


def _add_xmeml_link(
    clip_el: ET.Element,
    ref_id: str,
    mediatype: str,
    track_idx: int,
    clip_idx: int,
) -> None:
    link = ET.SubElement(clip_el, "link")
    ET.SubElement(link, "linkclipref").text = ref_id
    ET.SubElement(link, "mediatype").text = mediatype
    ET.SubElement(link, "trackindex").text = str(track_idx)
    ET.SubElement(link, "clipindex").text = str(clip_idx)


def export_xmeml(tl: dict, out_path: pathlib.Path) -> None:
    """Write FCP7 XML (xmeml version 4) for Adobe Premiere Pro and DaVinci Resolve."""
    tb: int = tl["timebase"]
    is_ntsc: bool = tl["ntsc"]

    root = ET.Element("xmeml", {"version": "4"})
    seq = ET.SubElement(root, "sequence", {"id": "sequence-1"})
    ET.SubElement(seq, "name").text = tl["name"]
    ET.SubElement(seq, "duration").text = str(tl["total_frames"])
    _add_rate_el(seq, tb, is_ntsc)

    tc = ET.SubElement(seq, "timecode")
    _add_rate_el(tc, tb, is_ntsc)
    ET.SubElement(tc, "string").text = "00:00:00:00"
    ET.SubElement(tc, "frame").text = "0"
    ET.SubElement(tc, "displayformat").text = "NDF"

    media = ET.SubElement(seq, "media")

    # Video section
    video = ET.SubElement(media, "video")
    v_fmt = ET.SubElement(video, "format")
    v_sc = ET.SubElement(v_fmt, "samplecharacteristics")
    _add_rate_el(v_sc, tb, is_ntsc)
    ET.SubElement(v_sc, "width").text = str(tl["width"])
    ET.SubElement(v_sc, "height").text = str(tl["height"])
    ET.SubElement(v_sc, "anamorphic").text = "FALSE"
    ET.SubElement(v_sc, "pixelaspectratio").text = "square"
    ET.SubElement(v_sc, "fielddominance").text = "none"

    v_track = ET.SubElement(video, "track")

    # Audio section
    audio = ET.SubElement(media, "audio")
    ET.SubElement(audio, "numOutputChannels").text = "2"
    a_fmt = ET.SubElement(audio, "format")
    a_sc = ET.SubElement(a_fmt, "samplecharacteristics")
    ET.SubElement(a_sc, "depth").text = "16"
    ET.SubElement(a_sc, "samplerate").text = "48000"
    a_track = ET.SubElement(audio, "track")

    defined_files: set[str] = set()

    # Pre-calculate 1-based clip indices in V1 and A1 tracks for <link> blocks
    audio_clip_indices: dict[int, int] = {}
    a_counter = 0
    for c in tl["clips"]:
        if c["asset"]["has_audio"]:
            a_counter += 1
            audio_clip_indices[c["index"]] = a_counter

    for v_idx, c in enumerate(tl["clips"], start=1):
        a = c["asset"]
        file_id = f"file-{c['source']}"
        v_clip_id = f"clipitem-v-{v_idx}"
        a_clip_idx = audio_clip_indices.get(c["index"])
        a_clip_id = f"clipitem-a-{a_clip_idx}" if a_clip_idx is not None else None

        vc = ET.SubElement(v_track, "clipitem", {"id": v_clip_id})
        ET.SubElement(vc, "name").text = a["name"]
        ET.SubElement(vc, "enabled").text = "TRUE"
        ET.SubElement(vc, "duration").text = str(a["media_frames"])
        _add_rate_el(vc, tb, is_ntsc)
        ET.SubElement(vc, "start").text = str(c["rec_start_frames"])
        ET.SubElement(vc, "end").text = str(c["rec_end_frames"])
        ET.SubElement(vc, "in").text = str(c["in_frames"])
        ET.SubElement(vc, "out").text = str(c["out_frames"])

        v_file_el = ET.SubElement(vc, "file", {"id": file_id})
        if file_id not in defined_files:
            _populate_xmeml_file(v_file_el, a, tb, is_ntsc)
            defined_files.add(file_id)

        if c["quote"]:
            comments = ET.SubElement(vc, "comments")
            ET.SubElement(comments, "mastercomment1").text = c["quote"]

        if a_clip_id is not None and a_clip_idx is not None:
            _add_xmeml_link(vc, v_clip_id, "video", 1, v_idx)
            _add_xmeml_link(vc, a_clip_id, "audio", 1, a_clip_idx)

            ac = ET.SubElement(a_track, "clipitem", {"id": a_clip_id})
            ET.SubElement(ac, "name").text = a["name"]
            ET.SubElement(ac, "enabled").text = "TRUE"
            ET.SubElement(ac, "duration").text = str(a["media_frames"])
            _add_rate_el(ac, tb, is_ntsc)
            ET.SubElement(ac, "start").text = str(c["rec_start_frames"])
            ET.SubElement(ac, "end").text = str(c["rec_end_frames"])
            ET.SubElement(ac, "in").text = str(c["in_frames"])
            ET.SubElement(ac, "out").text = str(c["out_frames"])
            ET.SubElement(ac, "file", {"id": file_id})
            st = ET.SubElement(ac, "sourcetrack")
            ET.SubElement(st, "mediatype").text = "audio"
            ET.SubElement(st, "trackindex").text = "1"
            _add_xmeml_link(ac, v_clip_id, "video", 1, v_idx)
            _add_xmeml_link(ac, a_clip_id, "audio", 1, a_clip_idx)

    ET.SubElement(v_track, "enabled").text = "TRUE"
    ET.SubElement(v_track, "locked").text = "FALSE"
    ET.SubElement(a_track, "enabled").text = "TRUE"
    ET.SubElement(a_track, "locked").text = "FALSE"

    ET.indent(root, space="  ")
    xml_body = ET.tostring(root, encoding="unicode")
    full_xml = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + xml_body + "\n"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(full_xml, encoding="utf-8")


def export_cmx3600(tl: dict, out_path: pathlib.Path) -> None:
    """Write CMX 3600 EDL with ASCII-safe reel/clip line + UTF-8 source/quote metadata."""
    tb: int = tl["timebase"]
    hour_offset = tb * 3600  # Standard 01:00:00:00 record start
    lines: list[str] = [
        f"TITLE: {tl['name']}",
        "FCM: NON-DROP FRAME",
        "",
    ]

    for idx, c in enumerate(tl["clips"], start=1):
        a = c["asset"]
        track_code = "AA/V" if a["has_audio"] else "V"
        src_in_tc = smpte_tc(a["tc_start_frames"] + c["in_frames"], tb)
        src_out_tc = smpte_tc(a["tc_start_frames"] + c["out_frames"], tb)
        rec_in_tc = smpte_tc(hour_offset + c["rec_start_frames"], tb)
        rec_out_tc = smpte_tc(hour_offset + c["rec_end_frames"], tb)

        lines.append(
            f"{idx:03d}  AX       {track_code:<5s} C        "
            f"{src_in_tc} {src_out_tc} {rec_in_tc} {rec_out_tc}"
        )
        lines.append(f"* FROM CLIP NAME: {ascii_safe_name(a['name'])}")
        lines.append(f"* SOURCE PATH: {a['path']}")
        if c["quote"]:
            clean_quote = " ".join(c["quote"].splitlines()).strip()
            lines.append(f"* QUOTE: {clean_quote}")
        lines.append("")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def export_srt(tl: dict, out_path: pathlib.Path) -> int:
    """Write timeline-mapped SRT cues from range quotes. Returns cue count."""
    frame_dur: Fraction = tl["frame_dur"]
    blocks: list[str] = []
    cue_num = 0
    for c in tl["clips"]:
        if not c["quote"]:
            continue
        cue_num += 1
        t_start = float(c["rec_start_frames"] * frame_dur)
        t_end = float(c["rec_end_frames"] * frame_dur)
        blocks.append(
            f"{cue_num}\n{srt_timestamp(t_start)} --> {srt_timestamp(t_end)}\n{c['quote']}\n"
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(blocks), encoding="utf-8")
    return cue_num


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("edl", help="Path to video-montage edl.json")
    ap.add_argument("--snap", metavar="EDIT_DIR",
                    help="Snap cuts to Deepgram word timings before exporting timeline")
    ap.add_argument("--fcpxml", metavar="OUT_FCPXML",
                    help="Write DaVinci Resolve / Final Cut Pro FCPXML 1.10 (.fcpxml)")
    ap.add_argument("--xmeml", metavar="OUT_XML",
                    help="Write Premiere Pro / Resolve FCP7 XML xmeml v4 (.xml)")
    ap.add_argument("--cmx3600", metavar="OUT_EDL",
                    help="Write CMX 3600 EDL (.edl)")
    ap.add_argument("--srt", metavar="OUT_SRT",
                    help="Write timeline-mapped SubRip subtitles from range quotes (.srt)")
    ap.add_argument("--name", default=None,
                    help="Sequence / project name (default: EDL name or filename stem)")
    args = ap.parse_args()

    if not any((args.fcpxml, args.xmeml, args.cmx3600, args.srt)):
        ap.error("Specify at least one output: --fcpxml, --xmeml, --cmx3600, or --srt")

    out_targets: dict[str, pathlib.Path] = {}
    for flag_name, raw_val in (
        ("fcpxml", args.fcpxml),
        ("xmeml", args.xmeml),
        ("cmx3600", args.cmx3600),
        ("srt", args.srt),
    ):
        if raw_val:
            try:
                out_targets[flag_name] = output_allowed(pathlib.Path(raw_val))
            except ValueError as exc:
                sys.exit(str(exc))

    edl_path = pathlib.Path(args.edl).resolve()
    snap_dir = pathlib.Path(args.snap) if args.snap else None

    try:
        prepared = prepare_edl(edl_path, snap_dir=snap_dir, preview=False)
    except EDLValidationError as exc:
        if not exc.problems:
            sys.exit(str(exc))
        return 1

    seq_name = (
        args.name
        or str(prepared["edl"].get("name") or "").strip()
        or edl_path.stem
    )
    tl = _build_timeline_model(prepared, seq_name=seq_name)

    if "fcpxml" in out_targets:
        export_fcpxml(tl, out_targets["fcpxml"])
        print(f"  fcpxml : {out_targets['fcpxml']} ({len(tl['clips'])} clips, {tl['total_frames']} frames)")
    if "xmeml" in out_targets:
        export_xmeml(tl, out_targets["xmeml"])
        print(f"  xmeml  : {out_targets['xmeml']} ({len(tl['clips'])} clips, {tl['total_frames']} frames)")
    if "cmx3600" in out_targets:
        export_cmx3600(tl, out_targets["cmx3600"])
        print(f"  cmx3600: {out_targets['cmx3600']} ({len(tl['clips'])} events)")
    if "srt" in out_targets:
        cues = export_srt(tl, out_targets["srt"])
        print(f"  srt    : {out_targets['srt']} ({cues} cues)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
