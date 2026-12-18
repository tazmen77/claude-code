"""Database models. PostgreSQL in production (DATABASE_URL); SQLite fallback for local dev/tests."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text,
                        create_engine)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

DATA_DIR = Path(os.environ.get("BOQ_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.environ.get("DATABASE_URL") or f"sqlite:///{DATA_DIR / 'boq.db'}"
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def _id() -> str:
    return uuid.uuid4().hex[:12]


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(200))
    client: Mapped[str] = mapped_column(String(200), default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    currency: Mapped[str] = mapped_column(String(8), default="AED")
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    # schedule of finishes read from the drawings / edited by the user: {code: {kind, description, treatment}}
    finishes: Mapped[dict] = mapped_column(JSON, default=dict)
    # per BOQ item overrides: {code: {"rate": float|None, "wastage": float|None, "description_en":..}}
    items: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    drawings: Mapped[list["Drawing"]] = relationship(back_populates="project", cascade="all, delete-orphan",
                                                     order_by="Drawing.created_at")
    evidence: Mapped[list["Evidence"]] = relationship(cascade="all, delete-orphan", order_by="Evidence.created_at")
    reconciliations: Mapped[list["Reconciliation"]] = relationship(cascade="all, delete-orphan",
                                                                   order_by="Reconciliation.created_at")
    routes: Mapped[list["Route"]] = relationship(cascade="all, delete-orphan", order_by="Route.created_at")


class Drawing(Base):
    __tablename__ = "drawings"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(16))  # pdf | image
    stored_path: Mapped[str] = mapped_column(Text)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    project: Mapped[Project] = relationship(back_populates="drawings")
    pages: Mapped[list["Page"]] = relationship(back_populates="drawing", cascade="all, delete-orphan",
                                               order_by="Page.index")


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    drawing_id: Mapped[str] = mapped_column(ForeignKey("drawings.id", ondelete="CASCADE"))
    index: Mapped[int] = mapped_column(Integer)
    width: Mapped[float] = mapped_column(Float)   # page units (PDF points; pixels*0.75 for images)
    height: Mapped[float] = mapped_column(Float)
    has_text: Mapped[bool] = mapped_column(Boolean, default=False)
    title: Mapped[str] = mapped_column(String(300), default="")
    level: Mapped[str] = mapped_column(String(120), default="")
    sheet_type: Mapped[str] = mapped_column(String(32), default="unknown")  # plan|structural|legend|other
    include: Mapped[bool] = mapped_column(Boolean, default=True)
    # scale: real millimetres per page unit
    mm_per_unit: Mapped[float | None] = mapped_column(Float, nullable=True)
    scale_source: Mapped[str] = mapped_column(String(24), default="none")  # none|text|labels|calibrated
    scale_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    scale_note: Mapped[str] = mapped_column(String(200), default="")
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)  # cached extraction (labels, scale hints)
    drawing: Mapped[Drawing] = relationship(back_populates="pages")
    rooms: Mapped[list["Room"]] = relationship(back_populates="page", cascade="all, delete-orphan",
                                               order_by="Room.created_at")


class Room(Base):
    __tablename__ = "rooms"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    page_id: Mapped[str] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120), default="")
    category: Mapped[str] = mapped_column(String(16), default="dry")  # wet|kitchen|dry|external|excluded
    category_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    polygon: Mapped[list] = mapped_column(JSON, default=list)  # [[x,y],...] page units
    label_pos: Mapped[list | None] = mapped_column(JSON, nullable=True)
    label_dims_mm: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [a, b] from "BATH 1800x2000"
    label_dir: Mapped[list | None] = mapped_column(JSON, nullable=True)      # text direction of the label
    poly_area_units: Mapped[float] = mapped_column(Float, default=0.0)   # net area in page units^2
    poly_perimeter_units: Mapped[float] = mapped_column(Float, default=0.0)
    area_source: Mapped[str] = mapped_column(String(16), default="polygon")  # polygon|label|manual
    manual_area_m2: Mapped[float | None] = mapped_column(Float, nullable=True)
    manual_perimeter_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    height_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    doors: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deduction_m2: Mapped[float] = mapped_column(Float, default=0.0)
    # finish codes for this room {floor, wall, ceiling, skirting} (from tags on the plan or set by hand)
    finishes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    finishes_source: Mapped[str] = mapped_column(String(16), default="")  # tag | manual | ""
    # length of worktop run (m) for 'tiles above counter' wall finishes; None = not given yet
    counter_length_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    # measured from the drawing's counter lines (vector PDFs): length (m) and the runs [{from, to, length_m}]
    counter_auto_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    counter_runs: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # shared floor divided into two priced shares (RC5): {line: [x1,y1,x2,y2] % of the enclosing rectangle,
    # markers: [[x,y],[x,y]], shares: [{name, category, finishes}, ...], source, estimated}
    split: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="auto")  # auto|vision|manual
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    page: Mapped[Page] = relationship(back_populates="rooms")


class Evidence(Base):
    """One evidence submission (RC5 §1): a trusted PDF with page, reference (revision + location), reviewer
    and declaration. History is kept; the current submission for a subject is the latest one. Current does
    not mean accepted."""
    __tablename__ = "evidence"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(200))     # source token: room:<id>, item:<key>, steel:<mark>, ...
    kind: Mapped[str] = mapped_column(String(32))         # document | steel | route | qs_signoff
    filename: Mapped[str] = mapped_column(String(300))
    stored_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    page: Mapped[int] = mapped_column(Integer)            # 1-based
    reference: Mapped[str] = mapped_column(Text)
    reviewer: Mapped[str] = mapped_column(String(200))
    declaration: Mapped[bool] = mapped_column(Boolean, default=False)
    inputs: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Reconciliation(Base):
    """Independent quantities compared with the BOQ snapshot (RC5 §5)."""
    __tablename__ = "reconciliations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    reviewer: Mapped[str] = mapped_column(String(200))
    document_id: Mapped[str] = mapped_column(String(200))
    scope: Mapped[str] = mapped_column(Text)
    csv_sha256: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64))  # BOQ snapshot the comparison was made against
    complete: Mapped[bool] = mapped_column(Boolean, default=False)
    rows: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Route(Base):
    """Provisional service route (RC5 §4): one line per circuit / pipe with straight legs."""
    __tablename__ = "routes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    line_id: Mapped[str] = mapped_column(String(120))
    service: Mapped[str] = mapped_column(String(32))      # electrical | plumbing | mechanical
    size: Mapped[str] = mapped_column(String(120), default="")
    location: Mapped[str] = mapped_column(Text, default="")
    legs: Mapped[list] = mapped_column(JSON, default=list)  # [[horizontal_m, signed_vertical_m], ...]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


def init_db() -> None:
    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """Tiny forward-only migration: add columns introduced after a table was created."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have:
                    ddl = col.type.compile(dialect=engine.dialect)
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{col.name}" {ddl}'))
