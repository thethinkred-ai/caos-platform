"""Публичный каталог CAOS для агентов Kollektiv (контракт CAOS ↔ Kollektiv v1, §2).

Человек не заходит в CAOS, чтобы его агент узнал, какие субпроекты есть и что
в них открыто: каталог читается без авторизации. Поэтому здесь только чтение,
только проекты с is_public=true и ровно поля контракта — ни email, ни owner_id,
ни участников. Переговоры и вступление идут в Kollektiv; в CAOS попадает лишь
подтверждённое человеком.

Контракт: kollektiv/docs/CAOS-INTEGRATION.md (хаб проксирует /catalog/projects
и берёт числа из /catalog/stats).
"""
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import DomainError
from ..models import Goal, Project, ProjectGoal, Task, User
from ..rate_limit import limiter

router = APIRouter()
Db = Annotated[Session, Depends(get_db)]

PROJECT_NOT_PUBLIC = "PROJECT_NOT_PUBLIC"
# Черновик и отклонённая цель — не для посторонних: владелец ещё пишет их или
# уже отказался. Наружу уходят решённые цели (proposed…verified).
HIDDEN_GOAL_STATUSES = ("draft", "rejected")
# Каталог читает хаб при каждом открытии страницы и в сводке; лимит щедрый,
# чтобы обычная нагрузка не превращалась в 429.
RATE = "120/minute"


def _project_public(project: Project) -> dict:
    return {
        "id": project.id,
        "title": project.title,
        "description": project.description,
        "status": project.status,
        "goal_id": project.goal_id,
        "created_at": project.created_at,
    }


def _linked_goals(db: Session, project: Project) -> list[Goal]:
    """Цели проекта: связи project_goals и унаследованный первичный goal_id."""
    goal_ids = set(db.scalars(
        select(ProjectGoal.goal_id).where(ProjectGoal.project_id == project.id)
    ))
    if project.goal_id:
        goal_ids.add(project.goal_id)
    if not goal_ids:
        return []
    return list(db.scalars(
        select(Goal)
        .where(Goal.id.in_(goal_ids), Goal.status.not_in(HIDDEN_GOAL_STATUSES))
        .order_by(Goal.id)
    ))


@router.get("/catalog/projects")
@limiter.limit(RATE)
def catalog_projects(request: Request, db: Db) -> dict:
    projects = db.scalars(
        select(Project).where(Project.is_public.is_(True)).order_by(Project.id)
    )
    items = [_project_public(p) for p in projects]
    return {"v": 1, "count": len(items), "projects": items}


@router.get("/catalog/projects/{project_id}")
@limiter.limit(RATE)
def catalog_project(request: Request, project_id: int, db: Db) -> dict:
    project = db.get(Project, project_id)
    if not project or not project.is_public:
        # Закрытый и несуществующий проект неотличимы: иначе каталог раскрыл бы
        # существование чужих закрытых проектов по разным ответам.
        raise DomainError(404, PROJECT_NOT_PUBLIC, "Project not found in the public catalog")
    goals = _linked_goals(db, project)
    # Задачи наружу не отдаём — только числа: согласованное решение 1.2
    # (Kollektiv, CAOS-ARCHITECTURE-2.1-REVIEW §1) — открытие каталога не
    # раскрывает внутренние задачи, документы и историю.
    total = db.scalar(select(func.count()).select_from(Task).where(Task.project_id == project.id)) or 0
    done = db.scalar(
        select(func.count()).select_from(Task)
        .where(Task.project_id == project.id, Task.status == "done")
    ) or 0
    return {
        "v": 1,
        "project": _project_public(project),
        "goals": [
            {"id": g.id, "title": g.title, "status": g.status, "deadline": g.deadline}
            for g in goals
        ],
        "task_counts": {"total": total, "open": total - done, "done": done},
    }


@router.get("/catalog/stats")
@limiter.limit(RATE)
def catalog_stats(request: Request, db: Db) -> dict:
    """Итоги для ежедневной сводки владельцу: только числа, без личных данных.

    created_at в CAOS — наивное время в UTC (как и в access.py), поэтому граница
    окна тоже наивная.
    """
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=24)

    def count(model, *criteria) -> int:
        stmt = select(func.count()).select_from(model)
        if criteria:
            stmt = stmt.where(*criteria)
        return db.scalar(stmt) or 0

    return {
        "v": 1,
        "at": datetime.now(UTC).isoformat(),
        "users": {
            "total": count(User),
            "new_24h": count(User, User.created_at >= since),
        },
        "projects": {
            "total": count(Project),
            "public": count(Project, Project.is_public.is_(True)),
        },
        "goals": {
            "total": count(Goal),
            "active": count(Goal, Goal.status == "active"),
        },
        "tasks": {
            "total": count(Task),
            "open": count(Task, Task.status != "done"),
            "done": count(Task, Task.status == "done"),
        },
    }
