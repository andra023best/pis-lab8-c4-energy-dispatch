"""Ручне розташування елементів діаграм Structurizr (замість розлогого autoLayout).

Structurizr local зберігає розташування у workspace.json поруч із workspace.dsl і зливає його з DSL під час
завантаження (для подань без autoLayout). Скрипт: експортує DSL у JSON, проставляє координати елементів за
LAYOUTS (одиниці Structurizr, y — вниз) і записує workspace/workspace.json.

Запуск:  python -X utf8 layout8.py      (далі python -X utf8 export_views.py)
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WAR = os.path.join(HERE, "tools", "structurizr-2026.09.19.war")
DSL = os.path.join(HERE, "workspace", "workspace.dsl")
OUT = os.path.join(HERE, "workspace", "workspace.json")

# ключ подання → {назва елемента: (x, y)}; розміри: елемент 520×360, особа 520×440
LAYOUTS = {
    "Context": {
        "Мешканець будинку": (0, 0), "Бухгалтер ОСББ": (640, 0), "Голова ОСББ": (1280, 0),
        "Енергодиспетчер": (1920, 0), "Черговий технік": (2700, 0),
        "ІС диспетчеризації енергозабезпечення": (1280, 860),
        "Служба сповіщень": (2700, 860),
        "Облікова система ОСББ": (0, 1600), "Сервіс графіків ОСР": (860, 1600),
        "Силове обладнання будинку": (1500, 1600), "Контролер ДГУ SmartGen": (2140, 1600),
    },
    "Containers": {
        "Мешканець будинку": (0, 0), "Бухгалтер ОСББ": (640, 0), "Голова ОСББ": (1280, 0),
        "Енергодиспетчер": (1920, 0), "Черговий технік": (2700, 0),
        "Веб-застосунок": (300, 800), "Сервер застосунку": (1080, 800), "Сервіс автоматики": (1860, 800),
        "База даних EnergyDispatch": (1080, 1380),
        "Служба сповіщень": (2700, 830),
        "Облікова система ОСББ": (300, 2020),
        "Сервіс графіків ОСР": (1500, 2020), "Силове обладнання будинку": (2140, 2020),
        "Контролер ДГУ SmartGen": (2780, 2020),
    },
    "Components": {
        "Сервер застосунку": (0, 700),
        "Приймач команд": (650, 700), "Планувальник циклів": (650, 1400),
        "Керування відсіканням": (1300, 250), "Керування ДГУ": (1300, 940), "Сервіс прогнозу автономності": (1300, 1630),
        "Репозиторії SQL Server": (2050, 0), "Адаптер силового обладнання": (2050, 460),
        "Адаптер контролера ДГУ": (2050, 920), "Клієнт графіків ОСР": (2050, 1380), "Адаптер сповіщень": (2050, 1840),
        "База даних EnergyDispatch": (2700, 0), "Силове обладнання будинку": (3350, 460),
        "Контролер ДГУ SmartGen": (3350, 920), "Сервіс графіків ОСР": (3350, 1380), "Служба сповіщень": (3350, 1840),
    },
    "UC06": {
        "Черговий технік": (0, 0), "Служба сповіщень": (1400, 40),
        "Веб-застосунок": (0, 700), "Сервер застосунку": (700, 700), "Сервіс автоматики": (1400, 700),
        "База даних EnergyDispatch": (1400, 1340), "Силове обладнання будинку": (2200, 40),
        "Контролер ДГУ SmartGen": (2250, 700),
    },
    "Deployment": {
        "Веб-застосунок [екземпляр]": (0, 450),
        "Тунель доступу": (800, 150), "Сховище резервних копій": (800, 800),
        "Зворотний проксі": (1600, 150), "Сервер застосунку [екземпляр]": (2250, 150),
        "Сервіс автоматики [екземпляр]": (2250, 800), "База даних EnergyDispatch [екземпляр]": (1600, 800),
    },
}


def elements_by_name(w):
    """Усі елементи моделі (з вкладеними) і екземпляри розгортання: назва → [id, …]."""
    out = {}

    def add(e):
        out.setdefault(e["name"], []).append(e["id"])

    m = w["model"]
    for p in m.get("people", []):
        add(p)
    for s in m.get("softwareSystems", []):
        add(s)
        for c in s.get("containers", []):
            add(c)
            for k in c.get("components", []):
                add(k)

    def walk_nodes(nodes):
        for n in nodes:
            add(n)
            for ci in n.get("containerInstances", []):
                cname = next(c["name"] for s in m["softwareSystems"] for c in s.get("containers", [])
                             if c["id"] == ci["containerId"])
                out.setdefault(cname + " [екземпляр]", []).append(ci["id"])
            for inf in n.get("infrastructureNodes", []):
                add(inf)
            walk_nodes(n.get("children", []))

    walk_nodes(m.get("deploymentNodes", []))
    return out


def spread_duplicates(v, w):
    """Кілька взаємодій між тією самою парою елементів (динамічна діаграма) — рознести лініями з вершиною."""
    rels = {}

    def collect(x):
        for r in x.get("relationships", []) or []:
            rels[r["id"]] = r
        for k in ("people", "softwareSystems", "containers", "components"):
            for e in x.get(k, []) or []:
                collect(e)

    collect(w["model"])
    pos = {e["id"]: (e.get("x", 0), e.get("y", 0)) for e in v.get("elements", [])}
    groups = {}
    for vr in v.get("relationships", []):
        r = rels.get(vr["id"])
        if r:
            groups.setdefault((r["sourceId"], r["destinationId"]), []).append(vr)
    for (src, dst), items in groups.items():
        if len(items) < 2 or src not in pos or dst not in pos:
            continue
        (x1, y1), (x2, y2) = pos[src], pos[dst]
        cx, cy = (x1 + x2) / 2 + 260, (y1 + y2) / 2 + 180   # центри (елемент 520×360)
        dx, dy = (y2 - y1), -(x2 - x1)                       # перпендикуляр
        n = (dx * dx + dy * dy) ** 0.5 or 1
        for i, vr in enumerate(items):
            off = (i - (len(items) - 1) / 2) * 230
            vr["vertices"] = [{"x": int(cx + dx / n * off), "y": int(cy + dy / n * off)}]


def main():
    tmp = tempfile.mkdtemp(prefix="lr8_json_")
    r = subprocess.run(["java", "-jar", WAR, "export", "-workspace", DSL, "-format", "json", "-output", tmp],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if "ERROR" in r.stdout + r.stderr:
        sys.exit(r.stdout + r.stderr)
    w = json.load(open(os.path.join(tmp, "workspace.json"), encoding="utf8"))
    names = elements_by_name(w)
    for group in w["views"].values():
        if not isinstance(group, list):
            continue
        for v in group:
            lay = LAYOUTS.get(v.get("key"))
            if not lay:
                continue
            ids_in_view = {e["id"] for e in v.get("elements", [])}
            pos = {}
            for name, xy in lay.items():
                cand = [i for i in names.get(name, []) if i in ids_in_view]
                if not cand:
                    sys.exit(f"{v['key']}: елемента «{name}» немає в поданні")
                pos[cand[0]] = xy
            missing = ids_in_view - set(pos)
            if missing:
                inv = {i: n for n, ids in names.items() for i in ids}
                print(f"  !! {v['key']}: без координат:", [inv.get(i, i) for i in missing])
            for e in v["elements"]:
                if e["id"] in pos:
                    e["x"], e["y"] = pos[e["id"]]
            v.pop("automaticLayout", None)
            xs = [xy[0] for xy in lay.values()]
            ys = [xy[1] for xy in lay.values()]
            v["paperSize"] = None
            v["dimensions"] = {"width": max(xs) + 640, "height": max(ys) + 620}
            spread_duplicates(v, w)
            print(f"  {v['key']}: {len(pos)} елементів розташовано")
    json.dump(w, open(OUT, "w", encoding="utf8"), ensure_ascii=False, indent=2)
    print("ok", OUT)


if __name__ == "__main__":
    main()
