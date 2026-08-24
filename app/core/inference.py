"""机器学习模型加载与推理。

V0.0.1 设计：
- ModelRegistry 在 FastAPI lifespan 启动时一次性加载 6 个模型至内存常驻。
- 真实模型缺失时，按 ALLOW_STUB_MODELS 配置加载 StubModel 跑通全链路。
- 推理为内存调用，满足"数秒内完成 6 模型推理"。
- 模型文件、版本、加载状态可经 /health 与 /admin/models 暴露。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from app.core.config import get_settings


# 6 构件键，顺序与 manifest.output_components 一致
MODEL_KEYS: list[str] = [
    "shotcrete",
    "steel_mesh",
    "bolt",
    "steel_arch",
    "secondary_lining",
    "advanced_support",
]


class SupportModel(Protocol):
    """模型统一接口：接收 7 维量化向量，输出该构件的类别码。"""

    def predict(self, input_vector: list[int]) -> int: ...


@dataclass
class StubModel:
    """桩模型：真实模型未到位时占位，保证全链路可联调。

    规则：按输入向量简单加权取模，映射到该构件码表的合法码区间。
    不同的输入会产生不同输出，但仅作联调用，不代表工程合理性。
    """

    key: str
    n_classes: int

    def predict(self, input_vector: list[int]) -> int:
        # 用输入向量求和后取模，确保落在 [0, n_classes) 内
        s = sum(input_vector)
        return s % self.n_classes


@dataclass
class ModelMeta:
    """单个模型的运行时元数据。"""

    key: str
    label: str
    loaded: bool
    is_stub: bool
    version: str
    file_name: str
    last_inferred_at: datetime | None = None


@dataclass
class ModelRegistry:
    """6 模型注册表：加载、推理、状态查询。"""

    mapping_dir: Path
    model_dir: Path
    allow_stub: bool = True
    _models: dict[str, SupportModel] = field(default_factory=dict)
    _metas: dict[str, ModelMeta] = field(default_factory=dict)
    _n_classes: dict[str, int] = field(default_factory=dict)
    _labels: dict[str, str] = field(default_factory=dict)

    # ---------- 加载 ----------
    def load_all(self) -> None:
        """启动时加载全部 6 模型。

        三级策略（每构件独立判定）：
        1) models/<key>.pkl 存在且可加载 -> 真实模型（_SklearnAdapter 包装）
        2) pkl 存在但加载抛异常 -> allow_stub=True 时回落到 StubModel，否则抛错
        3) pkl 不存在 -> allow_stub=True 时用 StubModel 占位，否则抛 FileNotFoundError

        这样真实模型可逐个 drop-in 替换，未到位的构件继续用桩，全链路不中断。
        """
        manifest = self._read_manifest()
        out_components = manifest["output_components"]

        for comp in out_components:
            key = comp["key"]
            label = comp["label"]
            mapping_file = comp["mapping_file"]
            # 类别数取自该构件码表 codes 的项数，约束模型输出范围
            n_classes = self._count_classes(mapping_file)
            self._n_classes[key] = n_classes
            self._labels[key] = label

            # V0.0.3：模型文件名由 manifest 的 model_file 声明（如 XGBoost_*_Classification_model.pkl）
            model_file = comp.get("model_file", f"{key}.pkl")
            pkl_path = self.model_dir / model_file
            meta_path = self.model_dir / f"{key}.meta.json"

            model: SupportModel | None = None
            version = "unknown"
            file_name = ""

            if pkl_path.exists():
                try:
                    model = self._load_real_model(pkl_path)
                    version, file_name = self._read_meta(meta_path, pkl_path)
                    # 真实模型的类别数以模型自身为准，避免码表滞后时越界码被钳到 0
                    real_n = getattr(model, "n_classes", None)
                    if real_n:
                        n_classes = real_n
                except Exception as e:  # noqa: BLE001
                    # 真实模型加载失败，按策略回落到桩
                    if not self.allow_stub:
                        raise RuntimeError(f"模型 {key} 加载失败且未启用桩模式：{e}") from e
                    model = StubModel(key=key, n_classes=n_classes)
                    version = f"stub(fallback:{e.__class__.__name__})"
                    file_name = f"{key}.pkl(stub)"
            else:
                # 文件缺失
                if not self.allow_stub:
                    raise FileNotFoundError(f"模型 {key} 缺失：{pkl_path}（未启用桩模式）")
                model = StubModel(key=key, n_classes=n_classes)
                version = "stub"
                file_name = f"{key}.pkl(missing->stub)"

            self._models[key] = model
            self._metas[key] = ModelMeta(
                key=key,
                label=label,
                loaded=True,
                is_stub=isinstance(model, StubModel),
                version=version,
                file_name=file_name,
            )

    def _read_manifest(self) -> dict[str, Any]:
        # manifest.json 声明 6 构件的 key/label/码表文件，是加载入口
        path = self.mapping_dir / "manifest.json"
        if not path.exists():
            raise FileNotFoundError(f"manifest 缺失：{path}")
        with path.open(encoding="utf-8") as f:
            return json.load(f)

    def _count_classes(self, mapping_file: str) -> int:
        # 从码表 codes 的项数推断类别数；码表缺失时返回 1（单类，桩输出恒为 0）
        path = self.mapping_dir / mapping_file
        if not path.exists():
            return 1
        with path.open(encoding="utf-8") as f:
            table = json.load(f)
        return len(table.get("codes", {}))

    def _load_real_model(self, pkl_path: Path) -> SupportModel:
        """加载真实 scikit-learn / joblib 模型，统一包装为 SupportModel 接口。"""
        try:
            import joblib  # 局部导入，避免无模型环境下测试时强依赖 joblib
        except ImportError as e:
            raise RuntimeError("joblib 未安装") from e
        obj = joblib.load(pkl_path)
        return _SklearnAdapter(obj)

    def _read_meta(self, meta_path: Path, pkl_path: Path) -> tuple[str, str]:
        # 优先读 <key>.meta.json 的 version；无 meta 文件时用 pkl 的 mtime 作版本
        if meta_path.exists():
            with meta_path.open(encoding="utf-8") as f:
                meta = json.load(f)
            return str(meta.get("version", "unknown")), meta_path.name
        mtime = datetime.fromtimestamp(pkl_path.stat().st_mtime, tz=timezone.utc)
        return mtime.strftime("%Y%m%d"), pkl_path.name

    # ---------- 推理 ----------
    def predict_all(self, input_vector: list[int]) -> dict[str, int]:
        """6 模型推理，返回 6 构件类别码。

        V0.0.1 顺序调用（6 次内存 predict，毫秒级）。
        越界兜底：模型输出超出 [0, n_classes) 时回落到 0，避免码还原报越界。
        """
        results: dict[str, int] = {}
        for key in MODEL_KEYS:
            model = self._models[key]
            code = int(model.predict(input_vector))
            # 越界兜底：限制到 [0, n_classes)，码还原依赖此区间
            n = self._n_classes.get(key, 1)
            if code < 0 or code >= n:
                code = 0
            results[key] = code
            # 记录最后推理时间，供 /admin/models 展示活跃度
            if key in self._metas:
                self._metas[key].last_inferred_at = datetime.now(tz=timezone.utc)
        return results

    # ---------- 状态 ----------
    def health(self) -> dict[str, Any]:
        # /health 与 /admin/models 共用此结构；models 列表按 MODEL_KEYS 固定顺序输出
        return {
            "loaded_count": sum(1 for m in self._metas.values() if m.loaded),
            "total": len(MODEL_KEYS),
            "stub_count": sum(1 for m in self._metas.values() if m.is_stub),
            "all_loaded": all(m.loaded for m in self._metas.values()),
            "models": [
                {
                    "key": m.key,
                    "label": m.label,
                    "loaded": m.loaded,
                    "is_stub": m.is_stub,
                    "version": m.version,
                    "file": m.file_name,
                    "last_inferred_at": m.last_inferred_at.isoformat() if m.last_inferred_at else None,
                }
                for m in (self._metas[k] for k in MODEL_KEYS if k in self._metas)
            ],
        }

    def reload(self) -> None:
        """热重载：清空后重新加载（供 POST /admin/models/reload）。

        V0.0.1 非线程安全：重载瞬间若有并发推理可能命中已清空的表。
        单机单进程下风险可接受，多 worker 部署需改为读写锁或替换式原子切换。
        """
        self._models.clear()
        self._metas.clear()
        self._n_classes.clear()
        self._labels.clear()
        self.load_all()


class _SklearnAdapter:
    """适配 scikit-learn / XGBoost 等模型到统一接口。

    支持 predict 方法返回单值或单元素数组。
    """

    def __init__(self, obj: Any) -> None:
        self._obj = obj
        self.n_classes = self._infer_n_classes(obj)

    @staticmethod
    def _infer_n_classes(obj: Any) -> int | None:
        """从已加载模型推断类别数（优先 n_classes_，其次 classes_ 长度）。"""
        for attr in ("n_classes_", "classes_"):
            v = getattr(obj, attr, None)
            if v is None:
                continue
            try:
                n = len(v)
            except TypeError:
                try:
                    n = int(v)
                except (TypeError, ValueError):
                    continue
            if n and n > 0:
                return n
        return None

    def predict(self, input_vector: list[int]) -> int:
        # 构造 2D 输入：1 行 N 列（N = 输入向量维度）
        import numpy as np  # 局部导入

        x = np.array([input_vector], dtype=int)
        pred = self._obj.predict(x)
        # pred 可能是 array([n]) 或 [n]
        if hasattr(pred, "__iter__"):
            return int(list(pred)[0])
        return int(pred)


# 单例
_registry: ModelRegistry | None = None


def get_registry() -> ModelRegistry:
    global _registry
    if _registry is None:
        s = get_settings()
        _registry = ModelRegistry(
            mapping_dir=s.mapping_dir_abs,
            model_dir=s.model_dir_abs,
            allow_stub=s.allow_stub_models,
        )
        _registry.load_all()
    return _registry
