"""Plugin system.

A panel is a Python function decorated with ``@panel``. It receives a
``PanelContext`` and returns a view (see ``sndesk.view``). Registering it
automatically adds its commands to the command line and its entry to the panel
menu. Form submissions and buttons call functions registered with ``@action``.

Built-in panels live in ``sndesk/panels``. Your own plugins go in the
top-level ``plugins/`` folder - every ``.py`` file there is loaded at start-up
(see ``plugins/example_plugin.py``).
"""
from __future__ import annotations

import importlib
import importlib.util
import logging
import pkgutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from .services import Services

log = logging.getLogger(__name__)


@dataclass
class PanelContext:
    services: "Services"
    ticker: str | None = None
    args: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)

    def arg(self, i: int, default: str | None = None) -> str | None:
        return self.args[i] if len(self.args) > i else default

    def param(self, name: str, default: Any = None) -> Any:
        v = self.params.get(name)
        return default if v in (None, "") else v

    @property
    def s(self) -> "Services":
        return self.services


@dataclass
class PanelSpec:
    id: str
    title: str
    func: Callable[[PanelContext], dict]
    commands: list[str]
    needs_ticker: bool = False
    refresh: int = 0              # auto-refresh seconds (0 = manual)
    size: str = "m"               # s | m | l | xl  (grid span)
    category: str = "General"
    help: str = ""
    args_help: str = ""

    def describe(self) -> dict:
        return {"id": self.id, "title": self.title, "commands": self.commands, "needs_ticker": self.needs_ticker,
                "refresh": self.refresh, "size": self.size, "category": self.category, "help": self.help,
                "args_help": self.args_help}


@dataclass
class ActionSpec:
    name: str
    func: Callable[["Services", dict], dict]
    help: str = ""


PANELS: dict[str, PanelSpec] = {}
ACTIONS: dict[str, ActionSpec] = {}
COMMANDS: dict[str, str] = {}  # command word -> panel id


def panel(id: str, title: str, commands: list[str] | tuple[str, ...] = (), needs_ticker: bool = False,
          refresh: int = 0, size: str = "m", category: str = "General", help: str = "", args_help: str = ""):
    def deco(fn: Callable[[PanelContext], dict]):
        spec = PanelSpec(id=id, title=title, func=fn, commands=[c.upper() for c in commands],
                         needs_ticker=needs_ticker, refresh=refresh, size=size, category=category, help=help,
                         args_help=args_help)
        if id in PANELS:
            log.warning("panel %s re-registered (plugin override)", id)
        PANELS[id] = spec
        for c in spec.commands:
            COMMANDS[c] = id
        return fn
    return deco


def action(name: str, help: str = ""):
    def deco(fn: Callable[["Services", dict], dict]):
        ACTIONS[name] = ActionSpec(name=name, func=fn, help=help)
        return fn
    return deco


_loaded = False


def load_plugins(extra_dir: Path | None = None) -> list[str]:
    """Import built-in panels and user plugins. Returns the list of loaded modules."""
    global _loaded
    loaded: list[str] = []
    if not _loaded:
        from . import panels as builtin
        for mod in pkgutil.iter_modules(builtin.__path__):
            importlib.import_module(f"{builtin.__name__}.{mod.name}")
            loaded.append(f"builtin:{mod.name}")
        _loaded = True
    if extra_dir and extra_dir.exists():
        for path in sorted(extra_dir.glob("*.py")):
            if path.name.startswith("_"):
                continue
            name = f"sndesk_user_plugin_{path.stem}"
            if name in sys.modules:
                continue
            try:
                spec = importlib.util.spec_from_file_location(name, path)
                module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
                sys.modules[name] = module
                spec.loader.exec_module(module)  # type: ignore[union-attr]
                loaded.append(f"plugin:{path.name}")
            except Exception:
                log.exception("failed to load plugin %s", path)
    return loaded
