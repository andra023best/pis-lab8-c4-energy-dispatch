# ЛР № 8 — модель C4 ІС диспетчеризації гібридного енергозабезпечення

Архітектурна модель інформаційної системи диспетчеризації енергозабезпечення багатоквартирного будинку (АКБ/інвертори, ДГУ, графіки відключень ОСР) за моделлю C4, описана мовою Structurizr DSL.

| Шлях | Зміст |
|---|---|
| `workspace/workspace.dsl` | Модель і подання: системний контекст, контейнери, компоненти «Сервісу автоматики», динамічна діаграма UC-06, розгортання Production |
| `workspace/workspace.json` | Ручне розташування елементів подань (генерує `layout8.py`) |
| `workspace/docs/` | Огляд архітектури та записи архітектурних рішень ADR-01…ADR-04 (`!docs`, `!adrs`) |
| `diagrams/` | Експортовані діаграми (PNG, SVG) з умовними позначеннями |
| `layout8.py`, `export_views.py` | Розташування елементів і експорт подань |

## Перегляд

```
java -jar structurizr.war local workspace
```

Відкрити http://localhost:8080 (Structurizr 2026.09.19, режим `local`, Java 21+).

## Перевірка й експорт

```
java -jar structurizr.war validate -workspace workspace/workspace.dsl
python layout8.py
python export_views.py
```
