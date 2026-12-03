"""SQLAlchemy 声明基类：所有 ORM 模型继承 Base，Alembic 由此生成迁移。"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
