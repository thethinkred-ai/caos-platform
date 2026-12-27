"""project visibility: публичный каталог для агентов Kollektiv.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-27

По умолчанию проект закрыт (is_public = false): его видят только владелец
и участники — прежнее поведение. Публичные проекты отдаются каталогом
/api/v1/catalog/* без авторизации (контракт CAOS ↔ Kollektiv v1, §1–§2).

Разом открываем 13 субпроектов ThinkRed, заведённых скриптом
scripts/caos_seed_subprojects.py (в проде это id 6–18; манифест —
scripts/subprojects_seed_2026-12-26.json). Так решение владельца от
26.12.2026 «открыть только эти 13» применяется вместе со схемой, без
ручного шага между миграцией и релизом. В остальных средах таких строк нет —
шаг ничего не меняет.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0018"
down_revision: Union[str, None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {c["name"] for c in inspector.get_columns("projects")}
    if "is_public" not in columns:
        op.add_column(
            "projects",
            sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    op.execute("UPDATE projects SET is_public = true WHERE id BETWEEN 6 AND 18")


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("is_public")
