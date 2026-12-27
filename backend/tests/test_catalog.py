"""Публичный каталог и видимость проекта (контракт CAOS ↔ Kollektiv v1, §1–§2).

Каталог читают агенты Kollektiv без входа: человек не заходит в CAOS, чтобы
его агент узнал, какие субпроекты есть. Отсюда три правила, которые проверяет
файл: наружу отдаются только открытые проекты и ровно поля контракта;
закрытый проект неотличим от несуществующего; черновые и отклонённые цели
не показываются.
"""
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.main import app
from app.models import AuditEvent, Goal, User
from tests.conftest import TestingSessionLocal, register_and_login

CONTRACT_PROJECT_FIELDS = {"id", "title", "description", "status", "goal_id", "created_at"}
CONTRACT_GOAL_FIELDS = {"id", "title", "status", "deadline"}


def anon() -> TestClient:
    """Клиент без cookie — так читает каталог хаб Kollektiv."""
    return TestClient(app)


def create_project(client, title="Проект", is_public=None, goal_id=None):
    payload = {"title": title, "description": "Описание проекта"}
    if is_public is not None:
        payload["is_public"] = is_public
    if goal_id is not None:
        payload["goal_id"] = goal_id
    response = client.post("/api/v1/projects", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def create_goal(client, title="Цель", propose=False):
    response = client.post("/api/v1/goals", json={"title": title, "description": "Описание цели"})
    assert response.status_code == 201, response.text
    goal_id = response.json()["id"]
    if propose:  # черновик становится предложением — и появляется в каталоге
        moved = client.post(f"/api/v1/goals/{goal_id}/transition", json={"action": "propose"})
        assert moved.status_code == 200, moved.text
    return goal_id


def set_status(model, row_id, status):
    db = TestingSessionLocal()
    try:
        db.get(model, row_id).status = status
        db.commit()
    finally:
        db.close()


def test_project_is_private_by_default_and_stays_out_of_catalog(client, outbox):
    register_and_login(client, outbox)
    project = create_project(client)

    assert project["is_public"] is False
    listed = anon().get("/api/v1/catalog/projects").json()
    assert listed == {"v": 1, "count": 0, "projects": []}
    detail = anon().get(f"/api/v1/catalog/projects/{project['id']}")
    assert detail.status_code == 404
    assert detail.json()["code"] == "PROJECT_NOT_PUBLIC"


def test_owner_opens_and_closes_project(client, outbox):
    user = register_and_login(client, outbox)
    project = create_project(client)

    opened = client.patch(f"/api/v1/projects/{project['id']}/visibility", json={"is_public": True})
    assert opened.status_code == 200, opened.text
    assert opened.json()["is_public"] is True
    assert anon().get("/api/v1/catalog/projects").json()["count"] == 1

    closed = client.patch(f"/api/v1/projects/{project['id']}/visibility", json={"is_public": False})
    assert closed.status_code == 200
    assert anon().get("/api/v1/catalog/projects").json()["count"] == 0

    actions = {(e.action, e.entity_id) for e in _audit(user["id"])}
    assert {("made_public", project["id"]), ("made_private", project["id"])} <= actions


def test_only_owner_changes_visibility(client, outbox):
    register_and_login(client, outbox)
    project = create_project(client)
    with TestClient(app) as stranger:
        register_and_login(stranger, outbox, email="other@example.com", display_name="Other")
        denied = stranger.patch(f"/api/v1/projects/{project['id']}/visibility", json={"is_public": True})
        assert denied.status_code == 403
    missing = client.patch("/api/v1/projects/999999/visibility", json={"is_public": True})
    assert missing.status_code == 404


def test_catalog_lists_only_public_projects_with_contract_fields(client, outbox):
    register_and_login(client, outbox)
    create_project(client, "Закрытый")
    second = create_project(client, "Открытый", is_public=True)
    third = create_project(client, "Тоже закрытый")
    client.patch(f"/api/v1/projects/{third['id']}/visibility", json={"is_public": True})

    response = anon().get("/api/v1/catalog/projects")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert [p["id"] for p in body["projects"]] == [second["id"], third["id"]]  # порядок по id
    assert set(body["projects"][0]) == CONTRACT_PROJECT_FIELDS
    assert "owner_id" not in response.text and "email" not in response.text


def test_catalog_detail_returns_decided_goals_and_tasks(client, outbox):
    register_and_login(client, outbox)
    project = create_project(client, "Открытый", is_public=True)
    decided = create_goal(client, "Решённая цель", propose=True)
    draft = create_goal(client, "Черновик цели")
    rejected = create_goal(client, "Отклонённая цель")
    set_status(Goal, rejected, "rejected")
    for goal_id in (decided, draft, rejected):
        linked = client.post(f"/api/v1/projects/{project['id']}/goals", json={"goal_id": goal_id})
        assert linked.status_code == 201, linked.text
    for title in ("Первая задача", "Вторая задача"):
        assert client.post(f"/api/v1/projects/{project['id']}/tasks",
                           json={"title": title}).status_code == 201

    body = anon().get(f"/api/v1/catalog/projects/{project['id']}").json()
    assert set(body["project"]) == CONTRACT_PROJECT_FIELDS
    assert [g["id"] for g in body["goals"]] == [decided]
    assert set(body["goals"][0]) == CONTRACT_GOAL_FIELDS
    assert body["goals"][0]["status"] == "proposed"
    # решение 1.2: каталог не раскрывает внутренние задачи — только числа
    assert body["task_counts"] == {"total": 2, "open": 2, "done": 0}
    assert "Первая задача" not in str(body) and "assignee_id" not in str(body)
    assert "Черновик" not in str(body) and "Отклонённая" not in str(body)


def test_catalog_detail_includes_legacy_primary_goal(client, outbox):
    """Проект, созданный с goal_id (унаследованная первичная связь), отдаёт эту цель."""
    register_and_login(client, outbox)
    goal_id = create_goal(client, "Цель проекта", propose=True)
    project = create_project(client, "С первичной целью", is_public=True, goal_id=goal_id)

    body = anon().get(f"/api/v1/catalog/projects/{project['id']}").json()
    assert [g["id"] for g in body["goals"]] == [goal_id]


def test_catalog_stats_counts_and_daily_window(client, outbox):
    owner = register_and_login(client, outbox)
    with TestClient(app) as second:
        register_and_login(second, outbox, email="second@example.com", display_name="Second")
    project = create_project(client, "Проект")
    create_project(client, "Открытый", is_public=True)
    create_project(client, "Лишний")
    active = create_goal(client, "Активная цель")
    create_goal(client, "Ещё цель")
    set_status(Goal, active, "active")
    for title in ("Одна", "Две", "Три"):
        assert client.post(f"/api/v1/projects/{project['id']}/tasks",
                           json={"title": title}).status_code == 201
    tasks = client.get(f"/api/v1/projects/{project['id']}/tasks").json()
    assert client.patch(f"/api/v1/tasks/{tasks[0]['id']}/complete").status_code == 200

    stats = anon().get("/api/v1/catalog/stats").json()
    assert set(stats) == {"v", "at", "users", "projects", "goals", "tasks"}
    assert stats["users"] == {"total": 2, "new_24h": 2}
    assert stats["projects"] == {"total": 3, "public": 1}
    assert stats["goals"] == {"total": 2, "active": 1}
    assert stats["tasks"] == {"total": 3, "open": 2, "done": 1}

    # пользователь недельной давности не попадает в «новые за сутки»
    db = TestingSessionLocal()
    try:
        old = [u for u in db.query(User).all() if u.id != owner["id"]][0]
        old_id = old.id
        old.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=7)
        db.commit()
    finally:
        db.close()
    assert anon().get("/api/v1/catalog/stats").json()["users"] == {"total": 2, "new_24h": 1}
    # снова внутри окна — попадает
    db = TestingSessionLocal()
    try:
        db.get(User, old_id).created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1)
        db.commit()
    finally:
        db.close()
    assert anon().get("/api/v1/catalog/stats").json()["users"]["new_24h"] == 2


def test_stats_never_expose_personal_data(client, outbox):
    register_and_login(client, outbox, email="secret-person@example.com", display_name="Secret Name")
    text = anon().get("/api/v1/catalog/stats").text
    assert "secret-person" not in text and "Secret Name" not in text


def _audit(user_id):
    db = TestingSessionLocal()
    try:
        return db.query(AuditEvent).filter(AuditEvent.actor_id == user_id).all()
    finally:
        db.close()
