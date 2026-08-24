"""数据库引擎与会话。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import get_settings


_settings = get_settings()
engine = create_engine(
    _settings.db_url,
    echo=False,
    connect_args={"check_same_thread": False},  # SQLite 多线程安全
)


def _add_column_fallback(table: str, column: str, type_sql: str) -> None:
    """老版 SQLite（<3.35）没有 IF NOT EXISTS：先用 PRAGMA 探测列存在再 ADD。

    被上面 init_db 异常分支兜底调用；新版 SQLite 根本走不到这里。
    """
    with engine.connect() as conn:
        rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        existing = {row[1] for row in rows}  # 第 1 列（name）是列名
        if column in existing:
            return
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {type_sql}"))
        conn.commit()


def init_db() -> None:
    """建表 + 轻量列迁移（V0.0.2 / V0.0.3 / V0.0.4 新增列向后兼容补加）。

    注意：SQLModel.metadata.create_all 对已存在的表**不会**自动补新列，
    这里用原生 DDL 做最小迁移：只在列不存在时 ALTER ADD，保证老库升级无副作用。
    """
    # 触发模型注册
    from app.core import models  # noqa: F401

    SQLModel.metadata.create_all(engine)

    # V0.0.2: GeoParamRecord 加 3 列（geo_overview + face_image_path + sketch_image_path）
    # SQLite 3.35+ 支持 ADD COLUMN IF NOT EXISTS，老版 SQLite 走 fallback 探测再加
    _migrate_add_column("geo_param_record", "geo_overview", "TEXT")
    _migrate_add_column("geo_param_record", "face_image_path", "TEXT")
    _migrate_add_column("geo_param_record", "sketch_image_path", "TEXT")

    # V0.0.3: GeoParamRecord 加 3 列（rock_grade + clearance + code_clearance）
    _migrate_add_column("geo_param_record", "rock_grade", "TEXT")
    _migrate_add_column("geo_param_record", "clearance", "TEXT")
    _migrate_add_column("geo_param_record", "code_clearance", "INTEGER DEFAULT 1")

    # V0.0.4: CycleIndex 加 working_face_id（可空外键，老循环保持 NULL）
    _migrate_add_column("cycle_index", "working_face_id", "INTEGER")

    # V0.0.6: WorkingFace 加 section 字段（可空，标识所属标段）
    _migrate_add_column("working_face", "section", "TEXT")

    # V0.0.7: WorkingFace 加 start_pile_no 字段（可空，标识开工桩号；累计进尺 = |事实进度桩号 - 开工桩号|）
    _migrate_add_column("working_face", "start_pile_no", "TEXT")

    # V0.0.7: SectionLog 加 today_progress / face_id / updated_pile_no 3 个字段
    _migrate_add_column("section_log", "today_progress", "REAL DEFAULT 0")
    _migrate_add_column("section_log", "face_id", "INTEGER")
    _migrate_add_column("section_log", "updated_pile_no", "TEXT")

    # V0.0.8: 标段+日期唯一约束前先做数据去重（一个标段同一日期只保留最新一条）
    _dedup_section_log_by_section_date()
    # V0.0.8: 创建 (section, log_date) 唯一索引，使"一个标段一份日志"在 DB 层强制生效
    _migrate_create_unique_index(
        "section_log", "ux_section_log_section_logdate", "(section, log_date)"
    )

    # V0.0.9: SectionLog 加 image_path 字段（设代日志形象图片，可空）
    _migrate_add_column("section_log", "image_path", "TEXT")

    # V0.0.11：把 section_log.image_path 旧数据迁移到 section_log_image 1:N 表
    _migrate_legacy_section_log_images()

    # V0.0.4: 启动种子 4 个工作面（仅在 working_face 表为空时插入，幂等）
    _seed_default_faces()

    # V0.0.6: 给已有工作面按 name 匹配写入 section（幂等 UPDATE，仅对 section 为空的行操作）
    _seed_section_assignments()

    # V0.0.7: 给已有工作面按 name 匹配写入 start_pile_no 开工桩号（幂等 UPDATE）
    _seed_start_pile_no()


def _seed_default_faces() -> None:
    """V0.0.4：首次启动时插入 4 个测试工作面（进口左/右线、出口左/右线）。

    幂等：仅当 working_face 表为空时才插入，重启或后续手动增删都不会覆盖。
    """
    from sqlmodel import Session, select  # 局部导入避免循环
    from app.core.models import WorkingFace  # 触发模型注册

    with Session(engine) as session:
        existing = session.exec(select(WorkingFace)).first()
        if existing is not None:
            return  # 已有数据，不动；后续可由用户在后台增删

        seed = [
            # 名称, 施工方法, 建筑限界, 事实进度桩号, 今日进尺, 累计进尺
            ("进口左线", "三台阶七步开挖法", "11.00×5.0m", "K35+120", 3.6, 128.4),
            ("进口右线", "三台阶七步开挖法", "11.00×5.0m", "K35+118", 3.4, 124.0),
            ("出口左线", "双侧壁导坑法",     "10.50×5.2m", "K36+020", 2.8,  96.5),
            ("出口右线", "双侧壁导坑法",     "10.50×5.2m", "K36+022", 2.9,  99.8),
        ]
        for name, method, cl, pile, today, cum in seed:
            session.add(WorkingFace(
                name=name,
                construction_method=method,
                clearance=cl,
                current_pile_no=pile,
                today_progress=today,
                cumulative_progress=cum,
            ))
        session.commit()


def _seed_section_assignments() -> None:
    """V0.0.6：把已有 4 个工作面按 name 匹配写入 section（幂等 UPDATE）。

    规则：
    - 进口左/右线 → 土建Ⅰ标
    - 出口左/右线 → 土建Ⅱ标
    - 仅当 section 字段为 NULL 时才 UPDATE；用户手动改过的不会被覆盖。
    - 新增的工作面若 name 不在 map 内，不动其 section。
    """
    from sqlmodel import Session, select  # 局部导入避免循环
    from app.core.models import WorkingFace

    section_map = {
        "进口左线": "土建Ⅰ标",
        "进口右线": "土建Ⅰ标",
        "出口左线": "土建Ⅱ标",
        "出口右线": "土建Ⅱ标",
    }
    with Session(engine) as session:
        for name, section in section_map.items():
            face = session.exec(
                select(WorkingFace).where(WorkingFace.name == name)
            ).first()
            if face is not None and not face.section:
                face.section = section
                session.add(face)
        session.commit()


def _seed_start_pile_no() -> None:
    """V0.0.7：把已有 4 个工作面按 name 匹配写入开工桩号 start_pile_no（幂等 UPDATE）。

    默认值（按用户先前在 _seed_default_faces 写入的事实进度桩号推算）：
    - 进口左/右线：事实进度 K35+120 / K35+118 → 开工 K35+000
    - 出口左/右线：事实进度 K36+020 / K36+022 → 开工 K35+900

    仅当 start_pile_no 为 NULL 时才 UPDATE；用户手动改过的不会被覆盖。
    """
    from sqlmodel import Session, select  # 局部导入避免循环
    from app.core.models import WorkingFace

    start_pile_map = {
        "进口左线": "K35+000",
        "进口右线": "K35+000",
        "出口左线": "K35+900",
        "出口右线": "K35+900",
    }
    with Session(engine) as session:
        for name, sp in start_pile_map.items():
            face = session.exec(
                select(WorkingFace).where(WorkingFace.name == name)
            ).first()
            if face is not None and not face.start_pile_no:
                face.start_pile_no = sp
                session.add(face)
        session.commit()


def _normalize_cumulative_progress() -> None:
    """V0.0.11：按公式 |事实进度桩号 - 开工桩号| 重算所有工作面的累计进尺。

    累计进尺是派生值（不应手填）；启动时幂等收敛历史/种子数据到公式结果。
    仅当 current_pile_no 与 start_pile_no 都能解析时才更新，否则保留原值。

    注意：此处不复用 app.api.pages.compute_cumulative_progress，避免
    db.py <-> pages.py 的运行时循环导入。
    """
    import re as _re  # 局部导入，避免污染模块级命名空间
    from sqlmodel import Session, select  # 局部导入避免循环
    from app.core.models import WorkingFace

    pile_re = _re.compile(r"^\s*([A-Za-z]*)\s*(\d+)\s*\+\s*(\d+)\s*(?:\.\d+)?\s*$")

    def _parse(pile: str | None) -> float | None:
        if not pile:
            return None
        m = pile_re.match(pile)
        if not m:
            return None
        try:
            return float(int(m.group(2)) * 1000 + int(m.group(3)))
        except (ValueError, IndexError):
            return None

    with Session(engine) as session:
        faces = session.exec(select(WorkingFace)).all()
        changed = False
        for f in faces:
            cur = _parse(f.current_pile_no)
            start = _parse(f.start_pile_no)
            if cur is None or start is None:
                continue
            computed = abs(cur - start)
            if abs(computed - (f.cumulative_progress or 0.0)) > 1e-9:
                f.cumulative_progress = computed
                changed = True
        if changed:
            session.commit()


def _migrate_add_column(table: str, column: str, type_sql: str) -> None:
    """单条列迁移：优先用 SQLite 3.35+ 的 IF NOT EXISTS，老版走 PRAGMA 探测。"""
    try:
        with engine.connect() as conn:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {type_sql}"))
            conn.commit()
    except Exception:
        _add_column_fallback(table, column, type_sql)


def _migrate_create_unique_index(table: str, index_name: str, columns_sql: str) -> None:
    """V0.0.8：幂等创建唯一索引。

    SQLite 没有 `CREATE INDEX IF NOT EXISTS` 的 UNIQUE 变体（`UNIQUE INDEX IF NOT EXISTS`
    早期版本不可用），所以用 PRAGMA 探测索引名后再决定是否创建，保证重复启动无副作用。
    """
    with engine.connect() as conn:
        rows = conn.execute(text(f"PRAGMA index_list({table})")).fetchall()
        existing = {row[1] for row in rows}  # 第 1 列是 index name
        if index_name in existing:
            return
        conn.execute(text(f"CREATE UNIQUE INDEX {index_name} ON {table} {columns_sql}"))
        conn.commit()


def _dedup_section_log_by_section_date() -> None:
    """V0.0.8：去重 —— 一个 (section, log_date) 只保留 id 最大（最新写入）的记录。

    为加唯一约束前的兼容步骤：V0.0.6/V0.0.7 期间没有唯一约束，可能已经存在同日多份日志；
    删除重复数据后再创建唯一索引，否则会失败。
    """
    with engine.connect() as conn:
        # 找重复组
        dups = conn.execute(text(
            "SELECT section, log_date, COUNT(*) AS c, MAX(id) AS keep_id "
            "FROM section_log GROUP BY section, log_date HAVING c > 1"
        )).fetchall()
        for section, log_date, _c, keep_id in dups:
            conn.execute(text(
                "DELETE FROM section_log WHERE section = :s AND log_date = :d AND id != :kid"
            ), {"s": section, "d": log_date, "kid": keep_id})
        if dups:
            conn.commit()


def _migrate_legacy_section_log_images() -> None:
    """V0.0.11：把旧 section_log.image_path 字段（V0.0.9 引入）中的单图数据迁移到
    section_log_image 1:N 表，使"同一天应可以上传多张照片"成为可能。

    幂等：只在旧字段非空、且 SectionLogImage 表中没有对应行时才插入；迁移完成后
    保留 section_log.image_path 字段（不 DROP），作为历史兼容，不影响新上传。
    """
    from sqlmodel import Session, select
    from app.core.models import SectionLog, SectionLogImage

    with Session(engine) as session:
        rows = session.exec(
            select(SectionLog).where(SectionLog.image_path.is_not(None))
        ).all()
        migrated = 0
        for rec in rows:
            if not rec.image_path:
                continue
            exists = session.exec(
                select(SectionLogImage).where(
                    SectionLogImage.log_id == rec.id,
                    SectionLogImage.rel_path == rec.image_path,
                )
            ).first()
            if exists is not None:
                continue
            session.add(SectionLogImage(
                log_id=rec.id,
                rel_path=rec.image_path,
                order_no=0,
            ))
            migrated += 1
        if migrated:
            session.commit()


@contextmanager
def session_scope() -> Iterator[Session]:
    """事务作用域：成功提交，异常回滚。"""
    with Session(engine) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def get_session() -> Iterator[Session]:
    """FastAPI 依赖注入用。"""
    with Session(engine) as session:
        yield session
