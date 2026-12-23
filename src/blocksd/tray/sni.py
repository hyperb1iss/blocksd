"""StatusNotifierItem and its menu, served directly over the session bus.

KDE and most panels read these two interfaces natively; GNOME reads them
through the AppIndicator extension. The desktop draws everything.

dbus-fast derives signatures from annotations at runtime, so this module must
not postpone their evaluation.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Annotated, Any

from dbus_fast import (
    DBusError,
    ErrorType,
    Message,
    MessageType,
    NameFlag,
    RequestNameReply,
    Variant,
)
from dbus_fast.aio import MessageBus
from dbus_fast.annotations import (
    DBusBool,
    DBusInt32,
    DBusObjectPath,
    DBusSignature,
    DBusStr,
    DBusUInt32,
    DBusVariant,
)
from dbus_fast.constants import PropertyAccess
from dbus_fast.service import ServiceInterface, dbus_method, dbus_property, dbus_signal

from blocksd.tray.state import Action, Row

log = logging.getLogger(__name__)

BUS_NAME = "tech.hyperbliss.blocksd.tray"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"
WATCHER = "org.kde.StatusNotifierWatcher"

_READ = PropertyAccess.READ

type _Properties = dict[str, Variant]
_Ids = Annotated[list[int], DBusSignature("ai")]
_ToolTip = Annotated[list[Any], DBusSignature("(sa(iiay)ss)")]


class Menu(ServiceInterface):
    """The com.canonical.dbusmenu protocol for one flat menu.

    Every changed layout gets new ids throughout. GNOME's host inserts new
    rows later than it moves known ones, so keeping some ids shuffles the menu.
    The previous rows stay valid for a click that crosses the change.
    """

    def __init__(self, on_action: Callable[[Action], None]) -> None:
        super().__init__("com.canonical.dbusmenu")
        self._on_action = on_action
        self._layout: dict[int, Row | None] = {}
        self._rows: dict[int, Row | None] = {}
        self._next_id = 1
        self._revision = 0

    def show(self, sections: list[list[Row]]) -> None:
        rows: list[Row | None] = []
        for section in sections:
            rows += [None, *section] if rows else section
        if rows == list(self._layout.values()):
            return
        layout = dict(enumerate(rows, self._next_id))
        self._next_id += len(rows)
        self._rows = self._layout | layout
        self._layout = layout
        self._revision += 1
        self.layout_updated()

    def _properties(self, row_id: int, names: list[str]) -> _Properties:
        if row_id == 0:
            properties = {"children-display": Variant("s", "submenu")}
        elif (row := self._rows[row_id]) is None:
            properties = {"type": Variant("s", "separator")}
        else:
            properties = {
                # A single underscore marks an access key.
                "label": Variant("s", row.label.replace("_", "__")),
                "enabled": Variant("b", row.action is not None),
            }
        return {name: value for name, value in properties.items() if not names or name in names}

    @dbus_property(_READ, "Version")
    def version(self) -> DBusUInt32:
        return 3

    @dbus_property(_READ, "Status")
    def status(self) -> DBusStr:
        return "normal"

    @dbus_method("GetLayout")
    def get_layout(
        self, parent: DBusInt32, depth: DBusInt32, names: Annotated[list[str], DBusSignature("as")]
    ) -> Annotated[tuple[int, list[Any]], DBusSignature("u(ia{sv}av)")]:
        children = [
            Variant("(ia{sv}av)", [row_id, self._properties(row_id, names), []])
            for row_id in self._layout
            if parent == 0 and depth != 0
        ]
        return self._revision, [parent, self._known_properties(parent, names), children]

    def _known_properties(self, row_id: int, names: list[str]) -> _Properties:
        if row_id != 0 and row_id not in self._rows:
            raise DBusError(ErrorType.INVALID_ARGS, f"unknown menu item {row_id}")
        return self._properties(row_id, names)

    @dbus_method("GetGroupProperties")
    def get_group_properties(
        self, ids: _Ids, names: Annotated[list[str], DBusSignature("as")]
    ) -> Annotated[list[Any], DBusSignature("a(ia{sv})")]:
        return [
            [row_id, self._properties(row_id, names)]
            for row_id in ids or [0, *self._layout]
            if row_id == 0 or row_id in self._rows
        ]

    @dbus_method("GetProperty")
    def get_property(self, row_id: DBusInt32, name: DBusStr) -> DBusVariant:
        try:
            return self._known_properties(row_id, [])[name]
        except KeyError as exc:
            raise DBusError(ErrorType.INVALID_ARGS, f"unknown property {name}") from exc

    @dbus_method("Event")
    def event(
        self, row_id: DBusInt32, kind: DBusStr, data: DBusVariant, timestamp: DBusUInt32
    ) -> None:
        self._handle(row_id, kind)

    @dbus_method("EventGroup")
    def event_group(self, events: Annotated[list[Any], DBusSignature("a(isvu)")]) -> _Ids:
        for row_id, kind, *_ in events:
            self._handle(row_id, kind)
        return [row_id for row_id, *_ in events if row_id != 0 and row_id not in self._rows]

    def _handle(self, row_id: int, kind: str) -> None:
        row = self._rows.get(row_id)
        if kind == "clicked" and row is not None and row.action is not None:
            self._on_action(row.action)

    @dbus_method("AboutToShow")
    def about_to_show(self, row_id: DBusInt32) -> DBusBool:
        return False

    @dbus_method("AboutToShowGroup")
    def about_to_show_group(
        self, ids: _Ids
    ) -> Annotated[tuple[list[int], list[int]], DBusSignature("aiai")]:
        return [], []

    @dbus_signal("LayoutUpdated")
    def layout_updated(self) -> Annotated[tuple[int, int], DBusSignature("ui")]:
        return self._revision, 0


class Item(ServiceInterface):
    """The org.kde.StatusNotifierItem that owns the icon."""

    def __init__(self, icons: Path, icon: str, title: str) -> None:
        super().__init__("org.kde.StatusNotifierItem")
        self._icons = icons
        self._icon = icon
        self._title = title

    def show(self, icon: str, title: str) -> None:
        if icon != self._icon:
            self._icon = icon
            self.new_icon()
        if title != self._title:
            self._title = title
            self.new_tooltip()

    @dbus_property(_READ, "Category")
    def category(self) -> DBusStr:
        return "Hardware"

    @dbus_property(_READ, "Id")
    def item_id(self) -> DBusStr:
        return "blocksd"

    @dbus_property(_READ, "Title")
    def item_title(self) -> DBusStr:
        return "blocksd"

    @dbus_property(_READ, "Status")
    def status(self) -> DBusStr:
        return "Active"

    @dbus_property(_READ, "IconName")
    def icon_name(self) -> DBusStr:
        return self._icon

    @dbus_property(_READ, "IconThemePath")
    def icon_theme_path(self) -> DBusStr:
        return str(self._icons)

    @dbus_property(_READ, "ToolTip")
    def tooltip(self) -> _ToolTip:
        return ["", [], self._title, ""]

    @dbus_property(_READ, "ItemIsMenu")
    def item_is_menu(self) -> DBusBool:
        return True

    @dbus_property(_READ, "Menu")
    def menu(self) -> DBusObjectPath:
        return MENU_PATH

    @dbus_signal("NewIcon")
    def new_icon(self) -> None: ...

    @dbus_signal("NewToolTip")
    def new_tooltip(self) -> None: ...


@contextlib.asynccontextmanager
async def session() -> AsyncGenerator[MessageBus]:
    """Connect to the desktop session. Logging out ends the block quietly."""
    bus = await MessageBus().connect()
    lost = (EOFError, ConnectionError)
    try:
        with contextlib.suppress(*lost):
            yield bus
    finally:
        bus.disconnect()
        with contextlib.suppress(*lost):
            await bus.wait_for_disconnect()


async def claim(bus: MessageBus, item: Item, menu: Menu) -> bool:
    """Serve the item, or return False when another companion already does."""
    bus.export(ITEM_PATH, item)
    bus.export(MENU_PATH, menu)
    reply = await bus.request_name(BUS_NAME, NameFlag.DO_NOT_QUEUE)
    return reply is RequestNameReply.PRIMARY_OWNER


async def stay_registered(bus: MessageBus) -> None:
    """Register with the tray now and each time one appears.

    A panel restart, or GNOME locking its screen, forgets every item.
    """
    appeared = asyncio.Event()

    def on_message(message: Message) -> None:
        if (
            message.message_type is MessageType.SIGNAL
            and message.member == "NameOwnerChanged"
            and message.body[0] == WATCHER
            and message.body[2]
        ):
            appeared.set()

    bus.add_message_handler(on_message)
    await bus.call(
        Message(
            destination="org.freedesktop.DBus",
            path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus",
            member="AddMatch",
            signature="s",
            body=[
                "type='signal',sender='org.freedesktop.DBus',"
                f"member='NameOwnerChanged',arg0='{WATCHER}'"
            ],
        )
    )
    while True:
        appeared.clear()
        reply = await bus.call(
            Message(
                destination=WATCHER,
                path="/StatusNotifierWatcher",
                interface=WATCHER,
                member="RegisterStatusNotifierItem",
                signature="s",
                body=[BUS_NAME],
            )
        )
        if reply.message_type is MessageType.ERROR:
            log.warning(
                "No system tray is running yet. GNOME needs the AppIndicator extension; "
                "the icon appears as soon as a tray does."
            )
        await appeared.wait()
