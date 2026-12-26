#!/usr/bin/env python3
"""Перенос субпроектов с thinkred.ru/project/dashboard.html (projects.json) в CAOS (таблица projects).

По умолчанию — репетиция (печатает, что будет сделано). Запись — только с флагом --apply.
Идемпотентность: проект с тем же title пропускается.
"""
import json
import os
import subprocess
import sys

PROJECTS_JSON = os.environ.get("SUBPROJECTS_JSON", "/root/hermes-project/thinkred-site/project/projects.json")
OWNER_ID = 2  # leonovdenis1985@gmail.com (владелец ThinkRed)

# Соответствие id каталога → цель CAOS (только там, где совпадение однозначно)
GOAL_LINKS = {
    "course-logic": 13,   # Курс «Наука логики» Гегеля — все 79 уроков
    "events": 8,          # Регулярная аналитика текущего момента
    "game": 9,            # Экономический симулятор...
    "caos": 10,           # CAOS: платформа коллективного целеполагания
}

STATUS_MAP = {"active": "active", "planned": "planned", "beta": "active"}


def psql(sql: str) -> str:
    r = subprocess.run(
        ["docker", "exec", "-i", "caos-platform-db-1", "sh", "-c",
         'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -P pager=off -At'],
        input=sql, text=True, capture_output=True,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip())
    return r.stdout.strip()


def q(text: str) -> str:
    """Dollar-quoted SQL literal (тег $q_$ не встречается в наших текстах)."""
    tag = "$txt$"
    if tag in text:
        raise ValueError("unexpected $txt$ in text")
    return tag + text + tag


def build_description(p: dict) -> str:
    parts = [p.get("summary", "").strip()]
    if p.get("metrics"):
        m = "; ".join(f"{x['label']}: {x['value']}" for x in p["metrics"])
        parts.append("Сейчас: " + m)
    if p.get("need"):
        parts.append("Нужно:\n" + "\n".join("• " + x for x in p["need"]))
    if p.get("agent_tasks"):
        parts.append("Задачи для агента:\n" + "\n".join("• " + x for x in p["agent_tasks"]))
    if p.get("links"):
        parts.append("Ссылки:\n" + "\n".join(f"• {l['label']}: {l['url']}" for l in p["links"]))
    parts.append(f"Каталог: https://thinkred.ru/project/dashboard.html (id: {p['id']})")
    return "\n\n".join(x for x in parts if x)


def main() -> int:
    apply = "--apply" in sys.argv
    data = json.load(open(PROJECTS_JSON, encoding="utf-8"))
    existing = {}
    rows = psql("select id || '|' || title from projects;\n")
    for line in rows.splitlines():
        if "|" in line:
            pid, title = line.split("|", 1)
            existing[title.strip()] = int(pid)

    todo = [p for p in data["projects"] if p["title"].strip() not in existing]
    print(f"В каталоге: {len(data['projects'])}; уже в CAOS: {len(data['projects']) - len(todo)}; к добавлению: {len(todo)}")
    for p in todo:
        gid = GOAL_LINKS.get(p["id"])
        print(f"  + {p['id']:<18} → {STATUS_MAP.get(p.get('status', 'active'), 'active'):<8} "
              f"цель={gid or '-'}  {p['title']}")

    if not todo:
        print("Нечего делать.")
        return 0
    if not apply:
        print("Репетиция. Для записи: --apply")
        return 0

    sql = ["BEGIN;"]
    for p in todo:
        title = p["title"].strip()
        desc = build_description(p)
        st = STATUS_MAP.get(p.get("status", "active"), "active")
        gid = GOAL_LINKS.get(p["id"])
        sql.append(
            "WITH ins AS ("
            f"INSERT INTO projects (title, description, status, goal_id, owner_id, created_at) "
            f"VALUES ({q(title)}, {q(desc)}, {q(st)}, {gid if gid else 'NULL'}, {OWNER_ID}, now()) "
            "RETURNING id) "
            f"INSERT INTO project_members (project_id, user_id, role) SELECT id, {OWNER_ID}, 'owner' FROM ins;"
        )
        if gid:
            sql.append(
                "INSERT INTO project_goals (project_id, goal_id, relation_type, created_by, created_at) "
                f"SELECT p.id, {gid}, 'serves', {OWNER_ID}, now() FROM projects p "
                f"WHERE p.title = {q(title)} AND NOT EXISTS ("
                f"SELECT 1 FROM project_goals pg WHERE pg.project_id = p.id AND pg.goal_id = {gid});"
            )
        sql.append(
            "INSERT INTO audit_events (actor_id, entity_type, entity_id, action, detail, created_at) "
            f"SELECT {OWNER_ID}, 'project', p.id, 'created', p.title, now() FROM projects p WHERE p.title = {q(title)} "
            "AND NOT EXISTS (SELECT 1 FROM audit_events ae WHERE ae.entity_type='project' AND ae.entity_id=p.id AND ae.action='created');"
        )
    sql.append("COMMIT;")
    out = psql("\n".join(sql) + "\n")
    print("SQL ok:", out.replace("\n", " ")[:300])
    print(psql("select id, status, left(title,60) || CASE WHEN goal_id IS NULL THEN '' ELSE '  → цель ' || goal_id END "
               "from projects order by id;\n"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
