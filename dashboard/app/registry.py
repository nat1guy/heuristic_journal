"""Module discovery: scans app/modules/*/module.py for an object named `module`."""

import importlib
import logging
import pkgutil
from pathlib import Path

from app.contract import Module

log = logging.getLogger(__name__)


def discover(package: str = "app.modules") -> list[Module]:
    pkg = importlib.import_module(package)
    found: dict[str, Module] = {}
    for info in pkgutil.iter_modules(pkg.__path__):
        if not info.ispkg:
            continue
        target = f"{package}.{info.name}.module"
        try:
            mod = importlib.import_module(target)
        except ModuleNotFoundError as e:
            if e.name == target:  # folder without a module.py
                continue
            log.exception("Module %s failed to import", info.name)
            continue
        except Exception:
            log.exception("Module %s failed to import", info.name)
            continue

        obj = getattr(mod, "module", None)
        if not isinstance(obj, Module):
            log.warning("%s has no `module` object of type Module; skipped", target)
            continue
        if obj.slug in found:
            log.warning("Duplicate module slug %r; skipped", obj.slug)
            continue
        if obj.template_dir is None:
            tdir = Path(mod.__file__).parent / "templates"
            if tdir.is_dir():
                obj.template_dir = tdir
        found[obj.slug] = obj
    return sorted(found.values(), key=lambda m: m.slug)
