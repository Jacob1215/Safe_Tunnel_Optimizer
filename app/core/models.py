"""SQLModel 数据表定义。

三张表均以桩号 + 循环编号为联合主键，按设计文档 4.3 节组织。
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel
from pydantic import ConfigDict


def _utcnow() -> datetime:
    """当前 UTC 时间（替代已弃用的 datetime.utcnow()）。"""
    return datetime.now(timezone.utc)


class CycleIndex(SQLModel, table=True):
    """循环索引表：桩号、循环编号、时间戳，供左栏列表筛选与联动。"""

    __tablename__ = "cycle_index"

    id: Optional[int] = Field(default=None, primary_key=True)
    pile_no: str = Field(index=True, description="隧道桩号，如 K35+120")
    cycle_no: int = Field(index=True, description="开挖循环编号")
    timestamp: datetime = Field(default_factory=_utcnow, index=True, description="数据接收时间")
    # V0.0.4 新增：所属工作面（可空，老数据保持 NULL，不破坏历史）
    working_face_id: Optional[int] = Field(
        default=None, index=True, foreign_key="working_face.id",
        description="所属工作面（形象面貌页引入，V0.0.4）",
    )

    model_config = ConfigDict(unique_together=("pile_no", "cycle_no"))


class WorkingFace(SQLModel, table=True):
    """隧道工程工作面（形象面貌页数据源）。

    V0.0.4 引入：每个工作面记录其施工方法、建筑限界、事实进度桩号、累计/今日进尺。
    CycleIndex.working_face_id 可空外键回指本表，保留 V0.0.3 之前老循环的 NULL 状态。
    """

    __tablename__ = "working_face"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True, description="工作面名称，如 进口左线")
    # V0.0.6 新增：所属标段（可空，老数据 NULL）。形如"土建Ⅰ标""土建Ⅱ标"。
    section: Optional[str] = Field(default=None, index=True, description="所属标段")
    construction_method: str = Field(description="施工方法，如 三台阶七步开挖法")
    clearance: str = Field(description="建筑限界，如 11.00×5.0m")
    current_pile_no: str = Field(description="事实进度桩号，如 K35+120")
    # V0.0.7 新增：开工桩号（可空，老数据 NULL）。累计进尺 = |事实进度桩号 - 开工桩号|
    start_pile_no: Optional[str] = Field(default=None, description="开工桩号，如 K35+000")
    today_progress: float = Field(default=0.0, description="今日进尺（m）")
    cumulative_progress: float = Field(default=0.0, description="累计进尺（m），V0.0.7 改为按公式计算")
    updated_at: datetime = Field(default_factory=_utcnow, description="最近更新时间")


class SectionLog(SQLModel, table=True):
    """设代日志（V0.0.6 新增）。

    按标段维度记录每天的设代工作内容。字段命名严格按需求文档编号（保留跳号 6 不补）。
    """
    __tablename__ = "section_log"

    id: Optional[int] = Field(default=None, primary_key=True)
    section: str = Field(index=True, description="所属标段，如 土建Ⅰ标")
    log_date: date = Field(index=True, description="日志日期")
    reporter: str = Field(default="", description="填报人")
    reviewer: str = Field(default="", description="审核人")
    weather: str = Field(default="", description="1、天气情况")
    progress_summary: str = Field(default="", description="2、工程进展简况")
    site_inspection: str = Field(default="", description="3.1、现场检查")
    site_acceptance: str = Field(default="", description="3.2、现场验收")
    geological_logging: str = Field(default="", description="3.3、地质现场编录及预报")
    design_doc: str = Field(default="", description="3.4、设计文件编制")
    meetings: str = Field(default="", description="4、会议情况")
    quality_safety: str = Field(default="", description="5、质量安全问题及处理")
    others: str = Field(default="", description="7、其他情况")
    suggestions: str = Field(default="", description="8、设代建议")
    # V0.0.7 新增：今日进尺（与工作面 today_progress 联动，单位 m）
    today_progress: float = Field(default=0.0, description="今日进尺（m，V0.0.7）")
    # V0.0.7 新增：关联工作面（用于联动更新该工作面的 today_progress / current_pile_no）
    face_id: Optional[int] = Field(default=None, index=True, description="关联工作面 ID（V0.0.7）")
    # V0.0.7 新增：保存时联动到工作面的新事实进度桩号（用户手填）
    updated_pile_no: Optional[str] = Field(default=None, description="新事实进度桩号（V0.0.7）")
    created_at: datetime = Field(default_factory=_utcnow, index=True, description="记录创建时间")
    # V0.0.9 新增：设代日志形象图片（相对 upload_dir）。用于"上传后展示在界面上"以及"导出 markdown 时另存为图片"
    image_path: Optional[str] = Field(default=None, description="形象图片文件名（相对 UPLOAD_DIR，V0.0.9；V0.0.11 起改由 SectionLogImage 1:N 存多张）")


class SectionLogImage(SQLModel, table=True):
    """V0.0.11：设代日志形象图片（1:N）。

    一条 SectionLog 可对应多张图片；用户需求"同一天应可以上传多张照片"。
    字段：log_id + 相对路径 + 上传时间；删除时同时从磁盘移除文件。
    """
    __tablename__ = "section_log_image"

    id: Optional[int] = Field(default=None, primary_key=True)
    log_id: int = Field(index=True, foreign_key="section_log.id", description="所属设代日志 ID")
    rel_path: str = Field(description="图片相对 UPLOAD_DIR 的文件名（含扩展名）")
    uploaded_at: datetime = Field(default_factory=_utcnow, index=True, description="上传时间")
    order_no: int = Field(default=0, description="排序号（前端按此升序展示）")


class ConstructionPlanImage(SQLModel, table=True):
    """V0.0.12：施工方案图（全局单图，可替换/删除）。

    界面正上方展示的施工方案图。上传新图时自动删旧图（"修改"=替换）。
    """
    __tablename__ = "construction_plan_image"

    id: Optional[int] = Field(default=None, primary_key=True)
    rel_path: str = Field(description="图片相对 UPLOAD_DIR 的文件名（含扩展名）")
    uploaded_at: datetime = Field(default_factory=_utcnow, index=True, description="上传时间")


class ProjectOverview(SQLModel, table=True):
    """V0.0.13：工程概况说明（全局单条，纯文本框）。

    展示工程的基本信息，仅文本框展示/编辑。
    """
    __tablename__ = "project_overview"

    id: Optional[int] = Field(default=None, primary_key=True)
    content: str = Field(default="", description="工程概况文本内容")
    updated_at: datetime = Field(default_factory=_utcnow, description="更新时间")


class GeoParamRecord(SQLModel, table=True):
    """地质参数表：原始围岩参数 + 7 维量化码。"""

    __tablename__ = "geo_param_record"

    id: Optional[int] = Field(default=None, primary_key=True)
    pile_no: str = Field(index=True)
    cycle_no: int = Field(index=True)
    timestamp: datetime = Field(default_factory=_utcnow, index=True)

    # 原始围岩参数
    rc_mpa: float = Field(description="岩石饱和单轴抗压强度 Rc，MPa")
    rock_strength: str
    integrity: str
    structure_type: str
    joint_combination: str
    groundwater_state: str
    special: str
    # V0.0.3 新增：围岩级别（Ⅰ~Ⅵ），人工下拉选择，仅存储/展示，不参与量化/推理
    rock_grade: Optional[str] = Field(default=None, description="围岩级别（Ⅰ~Ⅵ，人工判定）")
    # V0.0.3 新增：建筑限界（自由文本），送入模型时解析为第 8 维整数码
    clearance: Optional[str] = Field(default=None, description="建筑限界（Clearance，自由文本）")
    # V0.0.2 新增：自由描述型概况（岩性、节理、不良地质等），纯备注，不参与量化/推理
    geo_overview: Optional[str] = Field(default=None, description="围岩地质概况（自由文本）")
    # V0.0.2 新增：掌子面照片、地质素描图的相对文件名（存 UPLOAD_DIR 内）。None 表示未上传。
    face_image_path: Optional[str] = Field(default=None, description="掌子面照片文件名（相对 UPLOAD_DIR）")
    sketch_image_path: Optional[str] = Field(default=None, description="地质素描图文件名（相对 UPLOAD_DIR）")

    # 7 维量化码（与输入向量顺序一致）
    code_rc: int
    code_rock_strength: int
    code_integrity: int
    code_structure_type: int
    code_joint_combination: int
    code_groundwater: int
    code_special: int
    # V0.0.3 新增：建筑限界量化码（第 8 维）
    code_clearance: int = Field(default=1)

    # 是否为人工编辑后版本（编辑未推荐前不覆盖历史）
    edited: bool = Field(default=False, description="是否经过人工编辑")


class SupportResultRecord(SQLModel, table=True):
    """支护结果表：6 构件类别码 + 配置编码字符串。"""

    __tablename__ = "support_result_record"

    id: Optional[int] = Field(default=None, primary_key=True)
    pile_no: str = Field(index=True)
    cycle_no: int = Field(index=True)
    timestamp: datetime = Field(default_factory=_utcnow, index=True, description="推理时间")

    # 6 构件类别码
    code_shotcrete: int
    code_steel_mesh: int
    code_bolt: int
    code_steel_arch: int
    code_secondary_lining: int
    code_advanced_support: int

    # 6 构件配置编码字符串（码还原后的可读配置）
    config_shotcrete: str
    config_steel_mesh: str
    config_bolt: str
    config_steel_arch: str
    config_secondary_lining: str
    config_advanced_support: str

    # 输入向量快照（7 维），用于追溯
    input_vector: str = Field(description="逗号分隔的 7 维量化码")
