"""配置解码：6 构件类别码 -> 配置编码字符串。

按设计文档 3.3 节，各模型输出类别码经映射表还原为配置编码字符串，
例如喷砼码 1 -> "C25_15_拱墙_无"。码表外置在 mappings/<构件>.json。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import get_settings


# 6 构件输出键，顺序与 manifest.output_components 一致：
# 喷砼 / 钢筋网 / 锚杆 / 钢拱架 / 二次衬砌 / 超前支护
OUTPUT_KEYS: list[str] = [
    "shotcrete",
    "steel_mesh",
    "bolt",
    "steel_arch",
    "secondary_lining",
    "advanced_support",
]


@dataclass(frozen=True)
class SupportResult:
    """6 构件推理结果，每项为 (类别码, 配置编码字符串)。"""

    shotcrete: tuple[int, str]
    steel_mesh: tuple[int, str]
    bolt: tuple[int, str]
    steel_arch: tuple[int, str]
    secondary_lining: tuple[int, str]
    advanced_support: tuple[int, str]

    def codes(self) -> dict[str, int]:
        # 仅取类别码字典，落库 component_codes 用
        return {k: getattr(self, k)[0] for k in OUTPUT_KEYS}

    def configs(self) -> dict[str, str]:
        # 仅取配置编码字典，前端右栏渲染用
        return {k: getattr(self, k)[1] for k in OUTPUT_KEYS}


class Decoder:
    """配置解码器：启动时加载 6 个构件码表 JSON，之后内存查询。"""

    def __init__(self, mapping_dir: Path | None = None) -> None:
        self.settings = get_settings()
        self.mapping_dir = mapping_dir or self.settings.mapping_dir_abs
        self._tables: dict[str, dict[str, Any]] = {}
        self._load_tables()

    def _load_tables(self) -> None:
        # 逐个加载 6 构件码表：shotcrete.json / steel_mesh.json / ...
        for key in OUTPUT_KEYS:
            fname = f"{key}.json"
            path = self.mapping_dir / fname
            if not path.exists():
                raise FileNotFoundError(f"构件码表缺失：{path}")
            with path.open(encoding="utf-8") as f:
                self._tables[key] = json.load(f)

    def decode(self, key: str, code: int) -> str:
        """单构件解码：类别码 -> 配置编码字符串。"""
        table = self._tables[key]["codes"]
        # 模型输出为 int，码表键为字符串，统一转 str 作字典键
        config = table.get(str(code))
        if config is None:
            # 越界码（模型输出超出码表范围）：回落到首项并标注，避免前端空白
            first = next(iter(table.values()), "未知")
            return f"{first}（码{code}越界）"
        return str(config)

    def decode_all(self, codes: dict[str, int]) -> SupportResult:
        """6 构件统一解码。

        V0.0.1 顺序解码（6 次内存查表，亚毫秒级）；
        后续模型增多可换 concurrent.futures 并行，当前无必要。
        """
        return SupportResult(
            shotcrete=(codes["shotcrete"], self.decode("shotcrete", codes["shotcrete"])),
            steel_mesh=(codes["steel_mesh"], self.decode("steel_mesh", codes["steel_mesh"])),
            bolt=(codes["bolt"], self.decode("bolt", codes["bolt"])),
            steel_arch=(codes["steel_arch"], self.decode("steel_arch", codes["steel_arch"])),
            secondary_lining=(codes["secondary_lining"], self.decode("secondary_lining", codes["secondary_lining"])),
            advanced_support=(codes["advanced_support"], self.decode("advanced_support", codes["advanced_support"])),
        )

    def table(self, key: str) -> dict[str, Any]:
        """供前端展示某构件完整码表。"""
        return self._tables[key]

    def field_order(self, key: str) -> list[str]:
        # 配置编码各字段顺序（如 喷砼: 强度_厚度_部位_钢筋网），前端拆列展示用
        return list(self._tables[key].get("field_order", []))

    def label(self, key: str) -> str:
        # 构件中文名，前端标题用
        return str(self._tables[key].get("label", key))


# 单例：解码器无状态，全局复用即可，避免重复读码表
_decoder: Decoder | None = None


def get_decoder() -> Decoder:
    """单例访问器，首次调用时加载码表。"""
    global _decoder
    if _decoder is None:
        _decoder = Decoder()
    return _decoder
