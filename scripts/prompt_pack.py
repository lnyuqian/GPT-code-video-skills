#!/usr/bin/env python3
"""
Storyboard Prompt Pack validator and renderer (stdlib only).

Consumes a machine-readable JSON pack containing per-shot image prompts and
video prompts, validates timeline coverage and required fields, then renders
copy-ready Markdown and a generation manifest for Muse / Seedance / Kling / Veo
/ generic video models.

This module is an additive layer on top of video_analyzer.py. It does not call
any network service and never spends generation credits.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path


SCHEMA_VERSION = 1
TARGETS = ("muse", "seedance", "kling", "veo", "generic")
TARGET_LABELS = {
    "muse": "Muse Video 2",
    "seedance": "Seedance 2.0",
    "kling": "Kling / 可灵",
    "veo": "Google Veo",
    "generic": "通用视频模型",
}
TARGET_LANG = {"muse": "zh", "seedance": "zh", "kling": "zh", "veo": "en", "generic": "both"}
TARGET_SHOT_LIMIT = {"muse": 30.0, "seedance": 15.0, "kling": 10.0, "veo": 8.0, "generic": None}
MODES = ("t2v", "i2v", "flf2v")

CLEAN_PLATE_ZH = "底片纯净：无字幕、无花字、无水印、无 Logo、无贴纸、无边框或画中画。"
CLEAN_PLATE_EN = "Clean plate: no subtitles, captions, watermarks, logos, stickers, borders, or picture-in-picture."
DEFAULT_RESTRICTIONS_ZH = (
    "不新增、不丢失角色或物件；脸型、发型、服装、道具与机械结构保持稳定；"
    "手指、四肢与车轮不穿模不变形；不换脸、不换衣、不跳轴；底片纯净。"
)
TIME_TOL = 0.06
PLACEHOLDER_RE = re.compile(r"<pending>|待填|待补|TODO|TBD", re.IGNORECASE)


def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _prompt_obj(value):
    if isinstance(value, dict):
        return value
    return {}


def _model_limits(pack):
    """Default per-generation limits, overridable via project.model_limits.

    Muse limits differ across surfaces/releases (10s in older notes, 30s measured
    on Muse Video 2 in Dec 2026). Users should verify their own surface and can
    set e.g. {"muse": 10} without editing code.
    """
    limits = dict(TARGET_SHOT_LIMIT)
    project = pack.get("project") or {}
    overrides = project.get("model_limits") or {}
    if isinstance(overrides, dict):
        for key, value in overrides.items():
            if key in limits and isinstance(value, (int, float)) and float(value) > 0:
                limits[key] = float(value)
    return limits


def _check_prompt(problems, where, obj, required_langs=("zh", "en"), min_len=24):
    prompt = _prompt_obj(obj)
    if not prompt:
        problems.append(f"{where}: 缺少提示词对象")
        return
    for lang in required_langs:
        value = _text(prompt.get(lang))
        if not value:
            problems.append(f"{where}.{lang}: 提示词为空")
        elif PLACEHOLDER_RE.search(value):
            problems.append(f"{where}.{lang}: 仍是占位符（{value[:40]}）")
        elif len(value) < min_len:
            problems.append(f"{where}.{lang}: 提示词过短（{len(value)} 字符），无法直接生成")


def validate_pack(pack, allow_gaps=False):
    """Return (errors, warnings) for a prompt pack dict."""
    errors = []
    warnings = []
    if not isinstance(pack, dict):
        return ["顶层必须是 JSON 对象"], warnings
    if pack.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version 必须为 {SCHEMA_VERSION}")

    project = pack.get("project")
    if not isinstance(project, dict):
        errors.append("缺少 project 对象")
        project = {}
    for key in ("title", "source_duration", "aspect_ratio"):
        if project.get(key) in (None, ""):
            errors.append(f"project.{key} 必填")
    try:
        source_duration = float(project.get("source_duration", 0))
    except (TypeError, ValueError):
        source_duration = 0.0
        errors.append("project.source_duration 必须是数字")
    if source_duration <= 0:
        errors.append("project.source_duration 必须大于 0")

    assets = pack.get("assets") or {}
    if not isinstance(assets, dict):
        errors.append("assets 必须是对象")
        assets = {}
    for kind in ("characters", "locations"):
        items = assets.get(kind) or []
        if not isinstance(items, list):
            errors.append(f"assets.{kind} 必须是数组")
            continue
        seen = set()
        for idx, item in enumerate(items):
            if not isinstance(item, dict) or not _text(item.get("id")):
                errors.append(f"assets.{kind}[{idx}] 缺少 id")
                continue
            if item["id"] in seen:
                errors.append(f"assets.{kind} 中 id 重复: {item['id']}")
            seen.add(item["id"])
            for lang in ("zh", "en"):
                if not _text(item.get(f"bible_{lang}")):
                    warnings.append(f"assets.{kind}[{item['id']}] 缺少 bible_{lang}")

    shots = pack.get("shots")
    if not isinstance(shots, list) or not shots:
        errors.append("shots 必须是非空数组")
        return errors, warnings

    gap_allowed = bool(allow_gaps or project.get("allow_gaps"))
    seen_ids = set()
    previous_end = 0.0
    previous_id = "START"
    intervals = []
    for idx, shot in enumerate(shots):
        if not isinstance(shot, dict):
            errors.append(f"shots[{idx}] 必须是对象")
            continue
        sid = _text(shot.get("id")) or f"#{idx + 1}"
        if sid in seen_ids:
            errors.append(f"镜头 id 重复: {sid}")
        seen_ids.add(sid)
        try:
            start = float(shot.get("start"))
            end = float(shot.get("end"))
            dur = float(shot.get("dur"))
        except (TypeError, ValueError):
            errors.append(f"{sid}: start/end/dur 必须是数字")
            continue
        if end <= start:
            errors.append(f"{sid}: end 必须大于 start")
            continue
        if abs((end - start) - dur) > TIME_TOL:
            errors.append(f"{sid}: dur={dur:.3f} 与 end-start={end - start:.3f} 不一致")
        if "is_duration_split" in shot and not isinstance(shot["is_duration_split"], bool):
            errors.append(f"{sid}.is_duration_split 必须是 true/false")
        if dur > 15.0:
            warnings.append(
                f"{sid}: 单镜 {dur:.2f}s 超过 15s；建议按 8–10s 拆为分析段并标记 is_duration_split=true"
                "（只表示分析切分，不是真实剪辑硬切点）"
            )
        if start < -TIME_TOL or end > source_duration + TIME_TOL:
            errors.append(f"{sid}: 区间 {start:.2f}–{end:.2f}s 超出成片时长 {source_duration:.2f}s")
        if not _text(shot.get("title")):
            errors.append(f"{sid}: title 必填")
        if not _text(shot.get("mode")):
            errors.append(f"{sid}: mode 必填（t2v / i2v / flf2v）")
        elif shot["mode"] not in MODES:
            errors.append(f"{sid}: 未知 mode {shot['mode']!r}，允许 {MODES}")
        mode = shot.get("mode")
        if mode in ("i2v", "flf2v") and not _text(shot.get("first_frame")):
            errors.append(f"{sid}: mode={mode} 需要 first_frame（首帧参考图路径）")
        if mode == "flf2v" and not _text(shot.get("last_frame")):
            errors.append(f"{sid}: mode=flf2v 需要 last_frame（尾帧参考图路径）")
        _check_prompt(errors, f"{sid}.image_prompt", shot.get("image_prompt"))
        _check_prompt(errors, f"{sid}.video_prompt", shot.get("video_prompt"))
        for optional in ("negative_prompt", "audio", "dialogue"):
            if optional in shot and not isinstance(shot[optional], dict):
                errors.append(f"{sid}.{optional} 必须是对象")
        if isinstance(shot.get("audio"), dict):
            _check_prompt(errors, f"{sid}.audio", shot["audio"], required_langs=("zh",), min_len=1)
        if isinstance(shot.get("dialogue"), dict) and _text(shot["dialogue"].get("text_zh")):
            if not _text(shot["dialogue"].get("speaker")):
                warnings.append(f"{sid}.dialogue 有台词但未写 speaker")
        if isinstance(shot.get("muse"), dict):
            beats = shot["muse"].get("beats")
            if not isinstance(beats, list) or not beats:
                warnings.append(f"{sid}.muse.beats 为空，将回退到 video_prompt")
            elif any(not _text(b) for b in beats):
                errors.append(f"{sid}.muse.beats 含空节拍")
        evidence = shot.get("evidence")
        if evidence is not None:
            if not isinstance(evidence, dict):
                errors.append(f"{sid}.evidence 必须是对象")
            else:
                confidence = evidence.get("confidence")
                if confidence is not None and confidence not in ("direct", "inferred", "uncertain", "unknown"):
                    warnings.append(f"{sid}.evidence.confidence={confidence!r} 不是 direct/inferred/uncertain/unknown")
                for field in ("frames", "facts", "uncertainties"):
                    if field in evidence and not isinstance(evidence[field], list):
                        errors.append(f"{sid}.evidence.{field} 必须是数组")
                    elif field in evidence and any(not _text(x) for x in evidence[field]):
                        errors.append(f"{sid}.evidence.{field} 不能含空字符串")
        overrides = shot.get("model_prompts") or {}
        if not isinstance(overrides, dict):
            errors.append(f"{sid}.model_prompts 必须是对象")
        else:
            for target, value in overrides.items():
                if target not in TARGETS:
                    errors.append(f"{sid}.model_prompts: 未知目标 {target!r}")
                elif not isinstance(value, dict):
                    errors.append(f"{sid}.model_prompts.{target} 必须是对象")
                else:
                    if not any(_text(value.get(lang)) for lang in ("zh", "en")):
                        errors.append(f"{sid}.model_prompts.{target} 至少需要 zh 或 en 文本")
        image_zh = _text(_prompt_obj(shot.get("image_prompt")).get("zh"))
        video_zh = _text(_prompt_obj(shot.get("video_prompt")).get("zh"))
        if image_zh and image_zh == video_zh:
            warnings.append(f"{sid}: image_prompt 与 video_prompt 完全相同，图/视频提示词可能未分工")
        intervals.append((start, end, sid))

    intervals.sort()
    for start, end, sid in intervals:
        if start < previous_end - TIME_TOL:
            errors.append(f"{sid}: 与 {previous_id} 时间重叠（{start:.2f}s < {previous_end:.2f}s）")
        elif start > previous_end + TIME_TOL and not gap_allowed:
            errors.append(f"{sid}: 与 {previous_id} 之间存在未覆盖空档（{previous_end:.2f}–{start:.2f}s）")
        if end > previous_end:
            previous_end, previous_id = end, sid
    if intervals:
        first_start = min(start for start, _, _ in intervals)
        last_end = max(end for _, end, _ in intervals)
        if abs(first_start) > TIME_TOL and not gap_allowed:
            errors.append(f"时间轴未从 0 开始（首镜 {first_start:.2f}s）")
        if abs(last_end - source_duration) > TIME_TOL * 2:
            errors.append(f"时间轴未覆盖到成片结尾（末镜 {last_end:.2f}s，目标 {source_duration:.2f}s）")

    targets = project.get("target_models") or list(TARGETS)
    if not isinstance(targets, list) or any(t not in TARGETS for t in targets):
        errors.append(f"project.target_models 只能取 {TARGETS}")
        targets = []
    limits = _model_limits(pack)
    for shot in shots:
        if not isinstance(shot, dict):
            continue
        try:
            dur = float(shot.get("dur", 0))
        except (TypeError, ValueError):
            continue
        for target in targets:
            limit = limits.get(target)
            if limit is not None and dur > limit + TIME_TOL:
                warnings.append(
                    f"{shot.get('id')}: 单镜 {dur:.2f}s 超过 {TARGET_LABELS[target]} 单次建议上限 {limit:g}s，"
                    "请拆分为多段或改用多镜连生分组"
                )

    groups = pack.get("generation_groups") or []
    if not isinstance(groups, list):
        errors.append("generation_groups 必须是数组")
        groups = []
    shot_map = {}
    for shot in shots:
        if isinstance(shot, dict) and _text(shot.get("id")):
            shot_map[shot["id"]] = shot
    seen_group_ids = set()
    grouped_shots = {}
    for idx, group in enumerate(groups):
        if not isinstance(group, dict):
            errors.append(f"generation_groups[{idx}] 必须是对象")
            continue
        gid = _text(group.get("id")) or f"G{idx + 1}"
        if gid in seen_group_ids:
            errors.append(f"generation_groups id 重复: {gid}")
        seen_group_ids.add(gid)
        if not _text(group.get("title")):
            warnings.append(f"{gid}: 未写 title")
        ids = group.get("shot_ids")
        if not isinstance(ids, list) or not ids:
            errors.append(f"{gid}: shot_ids 必须是非空数组")
            continue
        target = group.get("target_model", "muse")
        if target not in TARGETS:
            errors.append(f"{gid}: 未知 target_model {target!r}")
        missing = [sid for sid in ids if sid not in shot_map]
        if missing:
            errors.append(f"{gid}: 引用了不存在的镜头 {missing}")
            continue
        for sid in ids:
            if sid in grouped_shots:
                errors.append(f"{gid}: 镜头 {sid} 已属于分组 {grouped_shots[sid]}")
            grouped_shots[sid] = gid
        ordered = sorted((shot_map[sid] for sid in ids), key=lambda s: float(s["start"]))
        group_start = float(ordered[0]["start"])
        group_end = float(ordered[-1]["end"])
        for prev, curr in zip(ordered, ordered[1:]):
            if float(curr["start"]) < float(prev["end"]) - TIME_TOL:
                errors.append(f"{gid}: 镜头 {prev['id']} 与 {curr['id']} 重叠或顺序错误")
            elif float(curr["start"]) > float(prev["end"]) + TIME_TOL:
                errors.append(f"{gid}: 镜头 {prev['id']} 与 {curr['id']} 之间不连续，不能合并为单次连生")
        declared_start = group.get("start")
        declared_end = group.get("end")
        if declared_start is not None and abs(float(declared_start) - group_start) > TIME_TOL:
            errors.append(f"{gid}: start 与首镜不一致（{declared_start} vs {group_start}）")
        if declared_end is not None and abs(float(declared_end) - group_end) > TIME_TOL:
            errors.append(f"{gid}: end 与末镜不一致（{declared_end} vs {group_end}）")
        meta_limits = (pack.get("project") or {}).get("model_limits") or {}
        if isinstance(meta_limits, dict) and target in meta_limits:
            try:
                limit = float(meta_limits[target])
            except (TypeError, ValueError):
                limit = TARGET_SHOT_LIMIT.get(target)
        else:
            limit = TARGET_SHOT_LIMIT.get(target)
        if limit is not None and (group_end - group_start) > limit + TIME_TOL:
            errors.append(
                f"{gid}: 分组时长 {group_end - group_start:.2f}s 超过 {TARGET_LABELS[target]} 单次上限 {limit:g}s"
            )
    if groups and shot_map and len(grouped_shots) != len(shot_map):
        ungrouped = sorted(set(shot_map) - set(grouped_shots))
        warnings.append(f"以下镜头未进入任何 generation_group: {', '.join(ungrouped)}")

    return errors, warnings


def _duration(shot):
    return float(shot["end"]) - float(shot["start"])


def _first_frame_basename(shot):
    value = _text(shot.get("first_frame"))
    return Path(value).name if value else ""


def _character_bible(pack, shot, lang):
    muse = shot.get("muse") or {}
    if _text(muse.get("character")):
        return muse["character"].strip()
    project = pack.get("project") or {}
    if _text(project.get(f"character_bible_{lang}")):
        return project[f"character_bible_{lang}"].strip()
    chars = ((pack.get("assets") or {}).get("characters") or [])
    parts = []
    for item in chars:
        bible = _text(item.get(f"bible_{lang}"))
        if bible:
            parts.append(f"{item.get('name') or item.get('id')}：{bible}")
    return "；".join(parts)


def _scene_bible(pack, shot, lang):
    muse = shot.get("muse") or {}
    if _text(muse.get("setting")):
        return muse["setting"].strip()
    project = pack.get("project") or {}
    return _text(project.get(f"scene_bible_{lang}")) or _text(project.get(f"style_bible_{lang}"))


def _shot_target_prompt(pack, shot, target):
    """Return copy-ready prompt for one shot + target (target's native language)."""
    lang = "en" if target == "veo" else "zh"
    override = (shot.get("model_prompts") or {}).get(target)
    if isinstance(override, dict):
        text = _text(override.get(lang)) or _text(override.get("zh"))
        if text:
            return text
    dur = _duration(shot)
    aspect = (pack.get("project") or {}).get("aspect_ratio", "")
    video_zh = _text(_prompt_obj(shot.get("video_prompt")).get("zh"))
    video_en = _text(_prompt_obj(shot.get("video_prompt")).get("en"))
    image_zh = _text(_prompt_obj(shot.get("image_prompt")).get("zh"))
    image_en = _text(_prompt_obj(shot.get("image_prompt")).get("en"))

    if target == "muse":
        muse = shot.get("muse") or {}
        beats = [_text(b) for b in (muse.get("beats") or []) if _text(b)]
        if beats:
            beats_block = "\n".join(f"  {b}" for b in beats)
        else:
            beats_block = "  " + video_zh
        camera = _text(muse.get("camera")) or _text(shot.get("camera")) or "固定机位，动作自然完成"
        sound = _text(muse.get("sound")) or _text((shot.get("audio") or {}).get("zh")) or "仅保留环境音与动作拟音"
        dialogue = _text(muse.get("dialogue")) or _text((shot.get("dialogue") or {}).get("text_zh"))
        restrictions = _text(muse.get("restrictions")) or DEFAULT_RESTRICTIONS_ZH
        lines = [
            f"[时长/画幅] {dur:.2f}秒 / {aspect}；本镜单独生成，不合并其他镜头。",
            f"一句话场景：{_text(muse.get('logline')) or shot.get('title', '')}",
            f"人物：{_character_bible(pack, shot, 'zh')}",
            f"场景：{_scene_bible(pack, shot, 'zh')}",
            "剧情/节拍（按时间轴）：",
            beats_block,
            f"镜头语言：{camera}",
            f"声音：{sound}",
        ]
        if dialogue:
            lines.append(f"对白：{dialogue}")
        lines.append(f"参考图说明：若附首帧图，只把它当作本镜第 0 秒的构图、人物、场景与光线基准，后续只生成动态。")
        lines.append(f"限制：{restrictions}")
        return "\n".join(lines)

    if target == "seedance":
        return (
            f"[Seedance 2.0｜图生视频｜本镜 {dur:.2f}s｜{aspect}｜单镜稳定生成]\n"
            "@图片1 是本镜首帧：严格继承其人物身份、服装、场景、机位、光线与画风，只生成后续动态，不重绘静态外观。\n"
            f"{video_zh}\n{CLEAN_PLATE_ZH}"
        )

    if target == "kling":
        frame = _first_frame_basename(shot)
        frame_line = f"首帧参考图：{frame}（仅作为第 0 秒基准）。\n" if frame else ""
        return (
            f"[可灵｜图生视频｜时长 {dur:.2f}s｜{aspect}]\n"
            f"{frame_line}{video_zh}\n{CLEAN_PLATE_ZH}"
        )

    if target == "veo":
        return (
            f"[Veo | {dur:.2f}s | {aspect} | image-to-video, first-frame anchored | native audio]\n"
            "Use the attached first frame only as the t=0 reference for identity, framing, set, light and style; animate forward from it.\n"
            f"{video_en}\n{CLEAN_PLATE_EN}"
        )

    return (
        f"[通用视频模型｜{'图生视频' if shot.get('mode') != 't2v' else '文生视频'}｜时长 {dur:.2f}s｜{aspect}]\n"
        f"【中文】\n{video_zh}\n{CLEAN_PLATE_ZH}\n\n【English】\n{video_en}\n{CLEAN_PLATE_EN}"
    )


def _shot_negative(shot, target):
    neg = _prompt_obj(shot.get("negative_prompt"))
    if target == "veo":
        return _text(neg.get("en")) or _text(neg.get("zh"))
    if target in ("muse",):
        return ""
    return _text(neg.get("zh")) or _text(neg.get("en"))


def _group_prompt(pack, group, target):
    shot_map = {s["id"]: s for s in pack["shots"]}
    shots = sorted((shot_map[sid] for sid in group["shot_ids"]), key=lambda s: float(s["start"]))
    g_start = float(shots[0]["start"])
    g_end = float(shots[-1]["end"])
    total = g_end - g_start
    aspect = (pack.get("project") or {}).get("aspect_ratio", "")
    if _text(group.get("prompt")):
        return group["prompt"].strip()
    # Short, non-redundant per-shot motion lines. The detailed self-contained
    # single-shot prompts (with full character/setting bibles) live in the
    # per-shot section; group prompts keep the timeline readable.
    def _motion(shot):
        if target == "veo":
            return _text(_prompt_obj(shot.get("video_prompt")).get("en"))
        return _text(_prompt_obj(shot.get("video_prompt")).get("zh"))

    def _camera(shot):
        muse = shot.get("muse") or {}
        return _text(muse.get("camera")) or (_text(shot.get("camera")) if isinstance(shot.get("camera"), str) else "")

    def _sound(shot):
        muse = shot.get("muse") or {}
        return _text(muse.get("sound")) or _text((shot.get("audio") or {}).get("zh")) or ""

    def _group_characters():
        # Union of the character bibles that actually appear in this group, so
        # a shot-specific state such as "only one finger visible" never leaks
        # into the whole-group character header.
        tokens = {"MIA": ("米娅", "Mia"), "BOT": ("小布", "Buddy", "BOT"), "MAN": ("男同事", "colleague")}
        haystack = json.dumps(shots, ensure_ascii=False)
        bibles = []
        for item in ((pack.get("assets") or {}).get("characters") or []):
            if any(tok in haystack for tok in tokens.get(str(item.get("id", "")).upper(), ())):
                bibles.append(_text(item.get("bible_zh")))
        return " ".join(b for b in bibles if b)

    if target == "muse":
        header = [
            f"[时长/画幅] {total:.2f}秒 / {aspect}；多镜连生，一段内完成 {len(shots)} 个镜头。",
            f"一句话场景：{group.get('title', '')}",
            f"人物：{_group_characters() or _character_bible(pack, shots[0], 'zh')}",
            "场景：按各节拍描述执行；全段统一金秋清晨世界观、奶油白/暖橙/墨绿配色与高细节 3D 动画电影质感。",
            "剧情/节拍（时间均从本段 0 秒起算；未标「连续」的镜头到点硬切，标「连续」的是同一镜头内部的分析切分）：",
        ]
    elif target == "seedance":
        header = [
            f"[Seedance 2.0 多镜参考生成｜本段 {total:.2f}s｜{aspect}｜{len(shots)} 个镜头]",
            "按以下时间码依次生成，到点硬切；人物、服装、场景、光线在整段内保持连续。若平台一次只接受单张参考图，请改用逐镜提示词逐条生成。",
        ]
    elif target == "kling":
        header = [
            f"[可灵多镜生成｜本段 {total:.2f}s｜{aspect}｜{len(shots)} 个镜头]",
            "每个时间码一项为一个镜头，镜头之间硬切；角色锚点全程不变。",
        ]
    elif target == "veo":
        header = [
            f"[Veo multi-shot | {total:.2f}s | {aspect} | {len(shots)} cuts | native audio]",
            "Follow the timestamps below exactly; hard cut at each boundary. Keep identity and set continuity.",
        ]
    else:
        header = [
            f"[通用多镜脚本｜本段 {total:.2f}s｜{aspect}｜{len(shots)} 个镜头]",
            "每个时间码为一个独立镜头，到点硬切。",
        ]
    body = []
    for shot in shots:
        start = float(shot["start"]) - g_start
        end = float(shot["end"]) - g_start
        label = "镜" if target != "veo" else "SHOT"
        boundary = "连续过渡" if shot.get("is_duration_split") else "到点硬切"
        if target == "muse":
            lines = [
                f"[{start:.2f}–{end:.2f}秒｜{label} {shot['id']}｜{shot.get('title', '')}｜{boundary}]",
                f"  动作与运镜：{_motion(shot)}",
            ]
            if _camera(shot):
                lines.append(f"  镜头语言：{_camera(shot)}")
            if _sound(shot):
                lines.append(f"  声音：{_sound(shot)}")
            dialogue = _text((shot.get("dialogue") or {}).get("text_zh"))
            if dialogue:
                lines.append(f"  对白：{dialogue}")
            body.append("\n".join(lines))
        else:
            lines = [
                f"[{start:.2f}s–{end:.2f}s | {label} {shot['id']} | {shot.get('title', '')} | {'CONTINUOUS' if shot.get('is_duration_split') else 'HARD CUT'}]",
                f"  {_motion(shot)}",
            ]
            if target != "veo" and _camera(shot):
                lines.append(f"  Camera: {_camera(shot)}")
            if target != "veo" and _sound(shot):
                lines.append(f"  Sound: {_sound(shot)}")
            body.append("\n".join(lines))
    if target == "veo":
        footer = CLEAN_PLATE_EN
    elif target == "muse":
        footer = (
            "全局限制：全段保持同一批角色的脸、发型与服装状态；每个镜头的首、尾动作按时间码完成；"
            + CLEAN_PLATE_ZH
        )
    else:
        footer = CLEAN_PLATE_ZH
    return "\n".join(header + body + [footer])


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _evidence_hashes(pack, pack_dir):
    result = {}
    for shot in pack.get("shots", []):
        ev = shot.get("evidence") or {}
        frames = ev.get("frames") if isinstance(ev, dict) else None
        if not isinstance(frames, list):
            continue
        for rel in frames:
            if not isinstance(rel, str) or not rel:
                continue
            candidate = Path(rel)
            if not candidate.is_absolute():
                candidate = Path(pack_dir) / rel
            if candidate.is_file():
                result[f"{shot['id']}::{rel}"] = _sha256_file(candidate)
    return result


def _image_markdown(pack, hashes):
    project = pack.get("project") or {}
    lines = [
        f"# 分镜图提示词｜{project.get('title', '')}",
        "",
        "> 用途：逐镜生成「该镜第 0 秒的关键帧 / 首帧图」。每段提示词都自包含，可直接交给文生图或图生图模型。",
        "> 生成后用首帧图配合同目录的视频提示词做图生视频；不要把这些词当视频运镜词使用。",
        "",
        "## 项目规格",
        "",
        f"- 来源：{project.get('source_url') or '（未提供）'}",
        f"- 成片：{project.get('source_duration')}s ｜ {project.get('aspect_ratio')} ｜ {project.get('resolution') or '未注明'} ｜ {project.get('source_fps') or '未注明'}fps",
        f"- 目标模型：{', '.join(project.get('target_models') or list(TARGETS))}",
    ]
    if _text(project.get("method_note")):
        lines += [f"- 方法说明：{project['method_note']}"]
    style_zh = _text(project.get("style_bible_zh"))
    if style_zh:
        lines += ["", "## 全局风格锁定（画风 Bible）", "", style_zh]
    chars = ((pack.get("assets") or {}).get("characters") or [])
    if chars:
        lines += ["", "## 角色 / 物件锁定卡", ""]
        for item in chars:
            lines += [f"### @{item['id']} {item.get('name', '')}", ""]
            if _text(item.get("bible_zh")):
                lines += [f"- 中文：{item['bible_zh']}"]
            if _text(item.get("bible_en")):
                lines += [f"- English: {item['bible_en']}"]
            lines.append("")
    locations = ((pack.get("assets") or {}).get("locations") or [])
    if locations:
        lines += ["", "## 场景锁定卡", ""]
        for item in locations:
            lines += [f"### @{item['id']} {item.get('name', '')}", ""]
            if _text(item.get("bible_zh")):
                lines += [f"- 中文：{item['bible_zh']}"]
            if _text(item.get("bible_en")):
                lines += [f"- English: {item['bible_en']}"]
            lines.append("")
    lines += ["", "## 逐镜提示词", ""]
    for shot in sorted(pack["shots"], key=lambda s: float(s["start"])):
        dur = _duration(shot)
        image = _prompt_obj(shot.get("image_prompt"))
        lines += [
            f"### {shot['id']}｜{shot['title']}",
            "",
            f"- 时间：{float(shot['start']):.2f}–{float(shot['end']):.2f}s（{dur:.2f}s）｜模式：`{shot['mode']}`",
        ]
        if _text(shot.get("first_frame")):
            lines.append(f"- 本镜首帧：`{shot['first_frame']}`")
        if shot.get("is_duration_split"):
            lines.append("- 时间轴说明：本镜与上一镜之间为**分析用时长切分**（同一连续镜头内部），不是剪辑硬切点。")
        ev = shot.get("evidence") or {}
        if isinstance(ev, dict) and ev:
            summary = "；".join(f"{k}={v}" for k, v in ev.items() if k != "frames" and isinstance(v, (str, int, float)))
            if summary:
                lines.append(f"- 证据/置信度：{summary}")
                if ev.get("frames") and isinstance(ev["frames"], list):
                    for rel in ev["frames"]:
                        digest = hashes.get(f"{shot['id']}::{rel}")
                        if digest:
                            lines.append(f"  - 证据帧 `{rel}`（SHA-256 `{digest[:16]}…`）")
        grid = shot.get("framing_grid")
        if isinstance(grid, dict) and grid:
            lines += ["", "**构图锚点（10% 网格，左右均以观看者视角为准）**", ""]
            for key, value in grid.items():
                lines.append(f"- {key}：{value}")
        lines += [
            "",
            "**中文生图提示词（复制整段）**",
            "",
            "```text",
            _text(image.get("zh")),
            "```",
            "",
            "**English image prompt**",
            "",
            "```text",
            _text(image.get("en")),
            "```",
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def _review_markdown(pack):
    """Human visual-review checklist: claims, doubts and original-evidence frames."""
    project = pack.get("project") or {}
    lines = [
        f"# 视觉复核清单｜{project.get('title', '')}",
        "",
        "> 先看全片联系表定位，再对疑点升级到原尺寸帧核对；不要把推断写成直接观察。",
        "> 每镜逐项确认：事实是否可见、疑点是否已解决、首帧是否可用。未核对完不要进入付费生成。",
        "",
        "| 镜头 | 时间 | 标题 | 置信度 | 已声明事实 | 待复核疑点 |",
        "|---|---|---|---:|---:|---:|",
    ]
    for shot in sorted(pack["shots"], key=lambda s: float(s["start"])):
        ev = shot.get("evidence") or {}
        lines.append(
            f"| {shot['id']} | {float(shot['start']):.2f}–{float(shot['end']):.2f}s | {shot.get('title', '')} | "
            f"{ev.get('confidence') or '-'} | {len(ev.get('facts') or [])} | {len(ev.get('uncertainties') or [])} |"
        )
    lines += ["", "## 逐镜核对", ""]
    for shot in sorted(pack["shots"], key=lambda s: float(s["start"])):
        ev = shot.get("evidence") or {}
        lines += [
            f"### {shot['id']}｜{shot['title']}（{float(shot['start']):.2f}–{float(shot['end']):.2f}s，置信度：{ev.get('confidence') or '未标注'}）",
            "",
        ]
        facts = ev.get("facts") or []
        uncertainties = ev.get("uncertainties") or []
        if facts:
            lines += ["**画面直接可见 / 已核对事实**", ""] + [f"- [x] {x}" for x in facts] + [""]
        else:
            lines += ["**画面直接可见 / 已核对事实**", "", "- [ ] （待补：对照原尺寸帧写下可见事实）", ""]
        if uncertainties:
            lines += ["**待复核疑点 / 推断边界**", ""] + [f"- [ ] {x}" for x in uncertainties] + [""]
        else:
            lines += ["**待复核疑点 / 推断边界**", "", "- 无已声明疑点（仍需目检首帧）。", ""]
        frames = ev.get("frames") or []
        if frames:
            lines += ["**证据帧**：" + " ｜ ".join(f"`{f}`" for f in frames), ""]
    lines += [
        "---",
        "",
        "## 生成前总复核",
        "",
        "- [ ] 所有镜头时间码首尾相接，总时长与参考片一致。",
        "- [ ] 每张首帧的身份、发型、服装、道具、机械结构、文字/时钟读数和构图已目检。",
        "- [ ] I2V / FLF2V 的首帧、尾帧没有黑屏、眨眼废帧、运动糊或额外字幕。",
        "- [ ] 视频提示词中没有要求生成字幕、花字、水印、Logo、贴纸或画中画。",
        "- [ ] 涉及对白/口型的镜头已确认说话人、台词文本与时长；不确定时标为「推断」。",
        "- [ ] 先小批量生成并抽帧对照，确认后再批量生成。",
        "",
    ]
    return "\n".join(lines)


def _target_usage(target):
    if target == "muse":
        return (
            "每条对应一个独立镜头，开头已写明时长与画幅。首帧图作为第 0 秒参考图一起提交；"
            "若平台不接受参考图，可按通用版补全静态外观。逐镜生成后按时间轴拼接最稳。"
        )
    if target == "seedance":
        return "`@图片1` 指本镜首帧图；在支持参考图绑定的入口上传首帧图后再粘贴提示词。多镜连生见单独文件。"
    if target == "kling":
        return "上传本镜首帧图 → 图生视频 → 粘贴正向提示词；负面词单独填入平台的负面提示词字段。"
    if target == "veo":
        return "English prompts. Attach the shot's first frame where the product offers image-to-video; keep native audio on if dialogue/SFX are required."
    return "中英双语版；选中与目标模型原生语言一致的一段，首帧图随提示词一并提交。"


def _video_markdown(pack, target, hashes, limits):
    project = pack.get("project") or {}
    lang_label = {"muse": "中文", "seedance": "中文", "kling": "中文", "veo": "English", "generic": "中英双语"}[target]
    lines = [
        f"# 视频提示词｜{TARGET_LABELS[target]}｜{project.get('title', '')}",
        "",
        f"> 语言：{lang_label}。{_target_usage(target)}",
        "> 每个镜头对应一条独立生成任务；镜头之间按时间码顺序拼接。首帧图只锁定第 0 秒，静态外观无需在动态词里重复堆砌。",
        "",
        "## 逐镜提示词",
        "",
    ]
    for shot in sorted(pack["shots"], key=lambda s: float(s["start"])):
        dur = _duration(shot)
        lines += [
            f"### {shot['id']}｜{shot['title']}",
            "",
            f"- 时间：{float(shot['start']):.2f}–{float(shot['end']):.2f}s ｜ 本镜时长：{dur:.2f}s ｜ 模式：`{shot['mode']}`",
        ]
        if _text(shot.get("first_frame")):
            lines.append(f"- 首帧图：`{shot['first_frame']}`")
        if shot.get("is_duration_split"):
            lines.append("- 时间轴说明：与上一镜为同一连续镜头的分析切分（非硬切），生成时不要在这一秒硬切。")
        if _text(shot.get("last_frame")):
            lines.append(f"- 尾帧图：`{shot['last_frame']}`")
        audio = shot.get("audio") or {}
        if _text(audio.get("zh")) or _text(audio.get("en")):
            lines.append(f"- 声音设计：{_text(audio.get('zh')) or _text(audio.get('en'))}")
        dialogue = shot.get("dialogue") or {}
        if _text(dialogue.get("text_zh")) or _text(dialogue.get("text_en")):
            lines.append(f"- 对白：{_text(dialogue.get('speaker'))}｜{_text(dialogue.get('text_zh')) or _text(dialogue.get('text_en'))}")
        lines += [
            "",
            "```text",
            _shot_target_prompt(pack, shot, target),
            "```",
            "",
        ]
        neg = _shot_negative(shot, target)
        if neg and target in ("kling", "veo"):
            lines += ["**负面提示词（单独字段）**" if target == "kling" else "**Negative prompt (separate field if available)**", "", "```text", neg, "```", ""]
    groups = pack.get("generation_groups") or []
    if groups:
        limit = limits.get(target)
        usable = []
        for group in groups:
            shot_map = {s["id"]: s for s in pack["shots"]}
            gshots = [shot_map[sid] for sid in group["shot_ids"] if sid in shot_map]
            if not gshots:
                continue
            gdur = max(float(s["end"]) for s in gshots) - min(float(s["start"]) for s in gshots)
            if limit is not None and gdur > limit + TIME_TOL:
                continue
            usable.append((group, gshots, gdur))
        if usable:
            lines += [
                "---",
                "",
                "## 可选快路径：多镜连生分组",
                "",
                "> 这是一次生成多个镜头的可选写法，适合支持多镜指令的模型；若平台只擅长单镜，请直接用上面的逐镜提示词，稳定性和可控性更高。",
                "",
            ]
            for group, gshots, gdur in usable:
                lines += [
                    f"### {group['id']}｜{group.get('title', '')}（{gdur:.2f}s，{len(gshots)} 镜）",
                    "",
                    "```text",
                    _group_prompt(pack, group, target),
                    "```",
                    "",
                ]
    return "\n".join(lines).rstrip() + "\n"


def render_pack(pack, out_dir, pack_dir, targets=None, allow_gaps=False):
    errors, warnings = validate_pack(pack, allow_gaps=allow_gaps)
    if errors:
        return errors, warnings, None
    targets = targets or list(TARGETS)
    limits = _model_limits(pack)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    hashes = _evidence_hashes(pack, pack_dir)
    files = {}

    image_md = _image_markdown(pack, hashes)
    (out / "分镜图提示词.md").write_text(image_md, encoding="utf-8")
    files["image_prompts"] = "分镜图提示词.md"
    (out / "视觉复核清单.md").write_text(_review_markdown(pack), encoding="utf-8")
    target_files = {}
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "project": pack.get("project", {}),
        "source_pack": str(Path(pack_dir, "prompt_pack.json")) if pack_dir else "prompt_pack.json",
        "targets": {},
        "evidence_sha256": hashes,
        "warnings": warnings,
    }
    all_groups = pack.get("generation_groups") or []
    for target in targets:
        md = _video_markdown(pack, target, hashes, limits)
        name = f"视频提示词_{TARGET_LABELS[target].split(' /')[0].replace(' ', '_')}.md"
        (out / name).write_text(md, encoding="utf-8")
        target_files[target] = name
        shot_entries = []
        for shot in sorted(pack["shots"], key=lambda s: float(s["start"])):
            entry = {
                "id": shot["id"],
                "title": shot.get("title", ""),
                "start": float(shot["start"]),
                "end": float(shot["end"]),
                "duration": round(_duration(shot), 3),
                "mode": shot["mode"],
                "first_frame": shot.get("first_frame"),
                "last_frame": shot.get("last_frame"),
                "prompt": _shot_target_prompt(pack, shot, target),
                "negative_prompt": _shot_negative(shot, target) or None,
                "audio": shot.get("audio"),
                "dialogue": shot.get("dialogue"),
            }
            shot_entries.append(entry)
        group_entries = []
        limit = limits.get(target)
        for group in all_groups:
            shot_map = {s["id"]: s for s in pack["shots"]}
            gshots = sorted((shot_map[sid] for sid in group["shot_ids"]), key=lambda s: float(s["start"]))
            gdur = float(gshots[-1]["end"]) - float(gshots[0]["start"])
            if limit is not None and gdur > limit + TIME_TOL:
                continue
            group_entries.append({
                "id": group["id"],
                "title": group.get("title", ""),
                "start": float(gshots[0]["start"]),
                "end": float(gshots[-1]["end"]),
                "duration": round(gdur, 3),
                "shot_ids": [s["id"] for s in gshots],
                "prompt": _group_prompt(pack, group, target),
            })
        manifest["targets"][target] = {
            "label": TARGET_LABELS[target],
            "language": TARGET_LANG[target],
            "prompt_file": name,
            "shots": shot_entries,
            "generation_groups": group_entries,
        }
    (out / "generation_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {
        "ok": True,
        "schema_version": SCHEMA_VERSION,
        "shots": len(pack["shots"]),
        "source_duration": float((pack.get("project") or {}).get("source_duration", 0)),
        "timeline_covered": round(sum(_duration(s) for s in pack["shots"]), 3),
        "targets": targets,
        "files": {
            "image_prompts": "分镜图提示词.md",
            "review_checklist": "视觉复核清单.md",
            "videos": target_files,
            "manifest": "generation_manifest.json",
        },
        "evidence_hashes": len(hashes),
        "warnings": warnings,
    }
    (out / "validation_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [], warnings, report


def cmd_validate(args):
    pack_path = Path(args.pack).resolve()
    pack = load_json(pack_path)
    errors, warnings = validate_pack(pack, allow_gaps=args.allow_gaps)
    for msg in warnings:
        print(f"[WARN] {msg}")
    for msg in errors:
        print(f"[ERROR] {msg}")
    print(f"validate: {len(errors)} error(s), {len(warnings)} warning(s) — {pack_path.name}")
    return 0 if not errors else 2


def cmd_build(args):
    pack_path = Path(args.pack).resolve()
    pack = load_json(pack_path)
    if args.targets == "all":
        targets = list(TARGETS)
    else:
        targets = [t.strip() for t in args.targets.split(",") if t.strip()]
        bad = [t for t in targets if t not in TARGETS]
        if bad:
            print(f"unknown target(s): {bad}; allowed: {TARGETS}")
            return 2
    errors, warnings, report = render_pack(pack, args.output, pack_path.parent, targets=targets, allow_gaps=args.allow_gaps)
    for msg in warnings:
        print(f"[WARN] {msg}")
    for msg in errors:
        print(f"[ERROR] {msg}")
    if errors:
        print(f"build failed: {len(errors)} validation error(s)")
        return 2
    print(f"OK: {report['shots']} shots, {report['timeline_covered']:.2f}s covered, {len(targets)} target(s)")
    print(f"output: {Path(args.output).resolve()}")
    for target in targets:
        print(f"  - {TARGET_LABELS[target]}: {report['files']['videos'][target]}")
    print(f"  - 分镜图提示词.md / 视觉复核清单.md / generation_manifest.json / validation_report.json")
    return 0


def main(argv=None):
    # Keep redirected Windows stdout/stderr UTF-8 so Chinese error messages stay
    # readable to test runners and callers instead of turning into cp936 mojibake.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Validate and render a storyboard image/video prompt pack.")
    sub = parser.add_subparsers(dest="command", required=True)

    pv = sub.add_parser("validate", help="Validate prompt_pack.json without writing outputs")
    pv.add_argument("pack")
    pv.add_argument("--allow-gaps", action="store_true", help="Allow intentional gaps in the timeline")
    pv.set_defaults(func=cmd_validate)

    pb = sub.add_parser("build", help="Validate and render copy-ready Markdown + JSON manifest")
    pb.add_argument("pack")
    pb.add_argument("-o", "--output", required=True)
    pb.add_argument("--targets", default="all", help="all or comma-separated: muse,seedance,kling,veo,generic")
    pb.add_argument("--allow-gaps", action="store_true", help="Allow intentional gaps in the timeline")
    pb.set_defaults(func=cmd_build)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
