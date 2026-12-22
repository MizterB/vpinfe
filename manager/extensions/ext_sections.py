"""The sections an extension declared for its own panel, after Details and Settings.

The extension answers what each section holds (facts, fields, rows) when it is opened, and
the actions its author placed there; core draws both as it draws every other panel. A field
is written when it is set, and the answer is the panel drawn again.
"""

from __future__ import annotations

from functools import partial
from typing import Any

from nicegui import ui

from common.extensions import host
from common.extensions.context import IN_PANEL
from common.failures import why
from common.i18n import t
from manager.extensions import ext_cells, ext_lists, ext_page, ext_row
from manager.kit import deeplink, offload, panel, verbs
from manager.kit.api import ApiClient

# Not a section of any other rail, and not a row's `ext:` either.
SECTION_PREFIX = deeplink.SECTION_PREFIX
SUBJECT = "extension"
LIST_PREFIX = SECTION_PREFIX + "list_"


def sections(context: dict[str, Any]) -> tuple[Any, ...]:
    """The rail's entries for the running extension's sections, in the order declared.
    Imported late: the rail is drawn by the workbench, which draws this."""
    from manager.workbench.core import Section

    record = context["extension"]["record"] or {}
    if record.get("state") != host.LOADED:
        return ()
    return (*(
        Section(SECTION_PREFIX + str(one["key"]), partial(_label, str(one["title"])),
                partial(_draw, one), subjects=frozenset({SUBJECT}),
                icon=str(one.get("icon") or ""), titled=True)
        for one in record.get("sections") or []),
        *(Section(LIST_PREFIX + str(one["key"]), partial(_label, str(one["title"])),
                  partial(_draw_list, one), subjects=frozenset({SUBJECT}),
                  icon=str(one.get("icon") or ""), titled=True)
          for one in panel_lists(record)))


def panel_lists(record: dict[str, Any]) -> list[dict[str, Any]]:
    """The lists the extension keeps in its own panel instead of the rail."""
    return [one for one in record.get("lists") or [] if one["area"] == IN_PANEL]


def keys(extensions: list[dict[str, Any]]) -> list[str]:
    """Every rail key an address can name for a running extension's own sections."""
    return [*(SECTION_PREFIX + str(one["key"]) for extension in extensions
              if extension.get("state") == host.LOADED
              for one in extension.get("sections") or []),
            *(LIST_PREFIX + str(one["key"]) for extension in extensions
              if extension.get("state") == host.LOADED for one in panel_lists(extension))]


def _label(title: str, _context: dict[str, Any]) -> str:
    return title


async def _draw(one: dict[str, Any], context: dict[str, Any]) -> None:
    record = context["extension"]["record"] or {}
    name = str(record.get("name") or "")
    route = f"/ext/{name}{one['base']}"
    offered = ext_page.placed(record, str(one["key"]))
    try:
        answer = await offload.io(ApiClient().ext_get, route)
    except Exception as exc:  # noqa: BLE001 - the section says why, never 500s
        with ui.column().classes("gap-0 manager-form w-full"):
            if offered:
                ext_page.action_lines(offered, name, context["refill"])
            panel.facts(ui, [panel.note(t("manager.community.read_failed", name=one["title"]),
                                        hint=why(exc))])
        return
    shown = answer.get("section") or {}
    redraw = context["rebuild"]

    async def written(_answer: Any) -> None:
        await redraw()

    held = {**await ext_cells.prepared(context, [shown]), "route": route,
            "redraw": written, "again": None}
    with ui.column().classes("gap-0 manager-form w-full"):
        if offered:
            ext_page.action_lines(offered, name, context["refill"])
        entries = ext_row.section_entries(shown, held)
        if entries:
            panel.facts(ui, entries)
        elif not offered:
            panel.facts(ui, [panel.note(t("manager.ext_sections.empty"))])


async def _draw_list(declared: dict[str, Any], context: dict[str, Any]) -> None:
    """A list kept in the panel: what puts something in it, then a line for each row with
    its state and the verbs of that row."""
    record = context["extension"]["record"] or {}
    name = str(record.get("name") or "")
    redraw = context["rebuild"]
    refill = context["refill"]
    now = await offload.io(ext_lists.as_it_stands, record)
    try:
        found = await offload.io(ApiClient().ext_get, f"/ext/{name}{declared['base']}")
        said = await offload.io(ext_lists.standing, name, str(declared.get("about") or ""))
    except Exception as exc:  # noqa: BLE001 - the section says why, never 500s
        with ui.column().classes("gap-0 manager-form w-full"):
            panel.facts(ui, [panel.note(t("manager.community.read_failed", name=declared["title"]),
                                        hint=why(exc))])
        return
    rows = [one for one in found.get("rows") or [] if isinstance(one, dict)]
    first = ext_lists.identifier_of(declared)
    under = [str(one) for one in first.get("under") or []]
    others = [one for one in declared.get("columns") or [] if one is not first]
    adding = [one for one in now.get("actions") or []
              if one.get("key") in {str(each["action"]) for each in declared.get("add") or []}]

    async def again() -> None:
        await redraw()

    async def act(one: dict[str, Any]) -> None:
        await ext_lists.run_act(now, str(declared.get("about") or ""), one, again)

    async def verb(row: dict[str, Any], each: dict[str, Any]) -> None:
        await ext_lists.run_verb(now, declared, each, [row], again)

    with ui.column().classes("gap-0 manager-form w-full"):
        if adding:
            ext_page.action_lines(adding, name, refill)
        for one in said.get("acts") or []:
            if isinstance(one, dict) and one.get("key") and "url" not in one:
                _act_line(one, act)
        entries: list[tuple[Any, ...]] = []
        for row in rows:
            line = " ".join(str(row[each]) for each in under if row.get(each) not in (None, ""))
            entries.append((str(row.get(first["field"]) or ""),
                            partial(_row_value, row, others, line,
                                    ext_lists.verb_entries(declared, [row],
                                                           partial(_verb_of, verb, row))
                                    if row.get("id") else [])))
        if entries:
            panel.facts(ui, entries)


def _verb_of(run: Any, row: dict[str, Any], each: dict[str, Any], _chosen: Any) -> Any:
    return run(row, each)


def _act_line(one: dict[str, Any], run: Any) -> None:
    with ui.element("div").classes("manager-acts"):
        with ui.element("div").props("role=button tabindex=0").classes("manager-act") \
                .on("click", lambda _e=None: run(one)) \
                .on("keydown.enter", lambda _e=None: run(one)):
            ui.icon(verbs.REFRESH).classes("manager-act-icon")
            ui.label(str(one.get("label") or one["key"])).classes("manager-act-name")


def _row_value(row: dict[str, Any], others: list[dict[str, Any]], line: str,
               menu: list[panel.Verb]) -> None:
    with ui.row().classes("items-center gap-2 no-wrap min-w-0 w-full"):
        with ui.column().classes("gap-0 min-w-0 grow"):
            if line:
                ui.label(line).classes("manager-fact-value truncate min-w-0")
            for column in others:
                value = row.get(column["field"])
                if value in (None, ""):
                    continue
                if column["kind"] == "state":
                    look = (column.get("states") or {}).get(str(value)) or {}
                    tier = {"warn": "warn", "bad": "bad"}.get(str(look.get("tier")), "quiet")
                    ui.label(str(look.get("label") or value)).classes(
                        "manager-member-chip manager-chip-" + tier)
                else:
                    ui.label(str(value)).classes("manager-help")
        if menu:
            _button, held = panel.menu_button(verbs.MORE, t("manager.needs.row_menu"))
            panel.verb_menu(held, line, menu)
