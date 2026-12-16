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
    # елемент 560×400, особа 560×480; ряди й колонки вирівняно, щоб лінії йшли прямо й не перетинались
    "Context": {
        "Мешканець будинку": (0, 0), "Правління ОСББ": (720, 0), "Енергодиспетчер": (1440, 0),
        "Черговий технік": (2160, 0),
        "ІС диспетчеризації енергозабезпечення": (900, 820), "Служба сповіщень": (2400, 840),
        "Облікова система ОСББ": (0, 1620), "Сервіс графіків ОСР": (720, 1620),
        "Силове обладнання": (1440, 1620), "Контролер ДГУ": (2160, 1620),
    },
    "Containers": {
        "Черговий технік": (0, 0), "Мешканець будинку": (720, 0), "Правління ОСББ": (1440, 0),
        "Енергодиспетчер": (2160, 0), "Служба сповіщень": (2900, 20),
        "Веб-застосунок": (360, 820), "Сервер застосунку": (1080, 820), "Сервіс автоматики": (1800, 820),
        "База даних": (1080, 1440),
        "Облікова система ОСББ": (0, 2140), "Сервіс графіків ОСР": (1800, 2140),
        "Силове обладнання": (2520, 2140), "Контролер ДГУ": (3240, 2140),
    },
    "Components": {
        "Сервер застосунку": (0, 520),
        "Приймач команд": (760, 520), "Планувальник": (760, 1560),
        "Керування ДГУ": (1520, 520), "Керування відсіканням": (1520, 1040), "Прогноз автономності": (1520, 1560),
        "Адаптер сповіщень": (2280, 0), "Адаптер контролера ДГУ": (2280, 520), "Репозиторії": (2280, 1040),
        "Адаптер обладнання": (2280, 1560), "Клієнт графіків ОСР": (2280, 2080),
        "Служба сповіщень": (3040, 0), "Контролер ДГУ": (3040, 520),
        "Силове обладнання": (3040, 1560), "Сервіс графіків ОСР": (3040, 2080),
    },
    "UC06": {
        "Черговий технік": (0, 0), "Служба сповіщень": (1440, 40),
        "Веб-застосунок": (0, 760), "Сервер застосунку": (720, 760), "Сервіс автоматики": (1440, 760),
        "База даних": (1440, 1480), "Силове обладнання": (2300, 40), "Контролер ДГУ": (2300, 760),
    },
    "Deployment": {
        "Веб-застосунок [екземпляр]": (0, 420),
        "Тунель доступу": (820, 120), "Сховище копій": (820, 780),
        "Зворотний проксі": (1640, 120), "Сервер застосунку [екземпляр]": (2300, 120),
        "База даних [екземпляр]": (1640, 780), "Сервіс автоматики [екземпляр]": (2300, 780),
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


XSCALE = 1.12  # горизонтальні відстані в LAYOUTS задано для ширини 560; елементи тепер 610

ROUTES = {  # (подання, від, до): вершини ламаної
    ("Containers", "Служба сповіщень", "Черговий технік"): [(3180, -150), (280, -150)],
}


def route_over_top(v, w):
    names = elements_by_name(w)
    rels = {}

    def collect(x):
        for r in x.get("relationships", []) or []:
            rels[r["id"]] = r
        for k in ("people", "softwareSystems", "containers", "components"):
            for e in x.get(k, []) or []:
                collect(e)

    collect(w["model"])
    for (view, a, b), pts in ROUTES.items():
        if v.get("key") != view:
            continue
        for vr in v.get("relationships", []):
            r = rels.get(vr["id"])
            if r and r["sourceId"] in names.get(a, []) and r["destinationId"] in names.get(b, []):
                vr["vertices"] = [{"x": int(x * XSCALE), "y": y} for x, y in pts]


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
        cx, cy = (x1 + x2) / 2 + 305, (y1 + y2) / 2 + 200   # центри (елемент 520×360)
        dx, dy = (y2 - y1), -(x2 - x1)                       # перпендикуляр
        n = (dx * dx + dy * dy) ** 0.5 or 1
        for i, vr in enumerate(items):
            off = (i - (len(items) - 1) / 2) * 360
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
                    e["x"], e["y"] = int(pos[e["id"]][0] * XSCALE), pos[e["id"]][1]
            v.pop("automaticLayout", None)
            xs = [xy[0] * XSCALE for xy in lay.values()]
            ys = [xy[1] for xy in lay.values()]
            v["paperSize"] = None
            v["dimensions"] = {"width": max(xs) + 760, "height": max(ys) + 1000}
            spread_duplicates(v, w)
            route_over_top(v, w)
            print(f"  {v['key']}: {len(pos)} елементів розташовано")
    json.dump(w, open(OUT, "w", encoding="utf8"), ensure_ascii=False, indent=2)
    print("ok", OUT)


if __name__ == "__main__":
    main()
