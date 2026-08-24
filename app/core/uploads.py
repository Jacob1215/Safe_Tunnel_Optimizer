"""图片上传辅助：掌子面照片 / 地质素描图的落盘、校验、URL 拼装。

V0.0.2 引入：两图不参与量化/推理，纯备注展示。
同一 (桩号, 循环号, 类别) 只保留**最新一份**，旧文件会被删除避免膨胀。
"""

from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, UploadFile, status

from app.core.config import get_settings

# 桩号里可能有 + / 空格等，安全化后再落文件名
_UNSAFE_CHAR = re.compile(r"[^A-Za-z0-9._-]+")
SUPPORTED_KINDS = ("face", "sketch")


def _safe(s: str) -> str:
    """把任意字符串安全化，便于当文件名。"""
    out = _UNSAFE_CHAR.sub("_", s).strip("_")
    return out or "x"


def _pick_suffix(settings, filename: str | None, head: bytes | None = None) -> str:
    """按“文件名后缀优先 → 简单 magic sniff → 兜底 .jpg”选合法扩展名。

    所有候选都必须落在 settings.allowed_image_suffixes 白名单里。
    """
    # 1) 原始文件名后缀
    if filename:
        sfx = Path(filename).suffix.lower()
        if sfx in settings.allowed_image_suffixes:
            return sfx

    # 2) 字节头 sniff（覆盖 base64 场景下没有 filename 的情况）
    if head:
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return ".png"
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            return ".webp"
        if head[:2] == b"\xff\xd8":
            return ".jpg"

    # 3) 兜底 JPEG（若 jpg 不在白名单则直接报 HTTPException）
    fallback = ".jpg"
    if fallback not in settings.allowed_image_suffixes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "缺少合法的图片扩展名，且白名单无兜底 JPG")
    return fallback


def _size_check(settings, nbytes: int) -> None:
    if nbytes > settings.max_image_bytes:
        limit_mb = settings.max_image_bytes / (1024 * 1024)
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"图片过大：单张上限 {limit_mb:.0f}MB，当前 {nbytes / (1024*1024):.1f}MB",
        )


def _target_pattern(settings, pile_no: str, cycle_no: int, kind: str) -> str:
    """返回 glob 匹配模式，用于清理旧文件。"""
    return f"{_safe(pile_no)}_{cycle_no}_{kind}.*"


def _save_bytes(settings, pile_no: str, cycle_no: int, kind: str,
                data: bytes, filename_hint: str | None) -> str:
    """落盘一张图片并返回相对文件名（供 /uploads/<name> 访问 & 存 DB）。

    同时清理同 (pile, cycle, kind) 下的旧图片，避免磁盘无限堆积。
    """
    if kind not in SUPPORTED_KINDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"未知图片类别 {kind}")

    _size_check(settings, len(data))
    upload_dir = settings.upload_dir_abs

    suffix = _pick_suffix(settings, filename_hint, head=data[:16] if data else None)
    rel_name = f"{_safe(pile_no)}_{cycle_no}_{kind}{suffix}"

    # 先删旧图（允许扩展名变化）
    pattern = _target_pattern(settings, pile_no, cycle_no, kind)
    for old in upload_dir.glob(pattern):
        if old.name != rel_name:  # 同名（同扩展名）直接覆盖写，不删自己
            try:
                old.unlink()
            except OSError:
                pass

    target = upload_dir / rel_name
    target.write_bytes(data)
    return rel_name


async def save_upload_file(
    pile_no: str,
    cycle_no: int,
    kind: Literal["face", "sketch"],
    file: UploadFile | None,
) -> str | None:
    """把 Web 端表单 (multipart) 的 UploadFile 落盘。没提供文件则返回 None。"""
    if file is None or file.filename in (None, "") and not file.size:
        return None
    data = await file.read()
    if not data:
        return None
    settings = get_settings()
    return _save_bytes(settings, pile_no, cycle_no, kind, data, file.filename)


def save_base64_image(
    pile_no: str,
    cycle_no: int,
    kind: Literal["face", "sketch"],
    b64: str | None,
) -> str | None:
    """把外部推送里的 base64 字符串（可选带 data:image/xxx;base64, 前缀）落盘。"""
    if b64 is None:
        return None
    s = b64.strip()
    if s == "":
        return None
    # 剥 data URI 前缀，并顺手提取 mime 作为后缀 hint
    hint_from_mime: str | None = None
    if s.lower().startswith("data:image/") and ";base64," in s:
        head, _, rest = s.partition(",")
        mime = head.split(";")[0].split(":")[-1]  # e.g. image/png
        hint_from_mime = "." + mime.split("/")[-1].lower().replace("jpeg", "jpg")
        s = rest
    try:
        data = base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{kind} 图片 base64 格式非法")
    settings = get_settings()
    return _save_bytes(settings, pile_no, cycle_no, kind, data, hint_from_mime)


def image_url(rel_name: str | None) -> str | None:
    """把 DB 存的相对文件名转成可直接放 <img src> 的 URL。"""
    if not rel_name:
        return None
    # 静态挂载点 /uploads；前面带 /，HTMX 与浏览器均按根路径解析
    return f"/uploads/{rel_name}"
