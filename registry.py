"""Register enabled local packages once, without importing disabled modules."""

import re
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path

import yaml

from agent_core.context_block import ContextSource, Organizer, RecallSource


@dataclass
class Module:
    tools: list = field(default_factory=list)
    prompt: str = ""
    context: ContextSource | None = None
    sync: object = None
    reindex: object = None
    recall: RecallSource | None = None
    extensions: tuple = ()
    sync_order: int = 0
    sidebar: object = None
    commands: dict = field(default_factory=dict)
    services: dict = field(default_factory=dict)
    startup: object = None
    shutdown: object = None
    organizer: Organizer | None = None


class Modules:
    def __init__(self, fast, settings=None):
        if settings is None:
            settings = yaml.safe_load(
                Path(__file__).with_name("modules.yaml").read_text("utf8")
            )["modules"]
        if not isinstance(settings, dict):
            raise ValueError("modules must be a mapping")
        self.items = {}
        self.services = {}
        self.commands = {}
        for name, options in settings.items():
            if (
                not re.fullmatch("[a-z][a-z0-9_]*", name)
                or not isinstance(options, dict)
                or type(options.get("enabled")) is not bool
            ):
                raise ValueError(f"Invalid module configuration: {name}")
            if not options["enabled"]:
                continue
            package = import_module(f"modules.{name}.module")
            module = package.register(fast, options)
            prompt = Path(package.__file__).with_name("prompt.txt")
            if prompt.is_file():
                module.prompt = prompt.read_text("utf8").strip()
            for group, values in (
                (self.services, module.services),
                (self.commands, module.commands),
            ):
                if group.keys() & values.keys():
                    raise ValueError(f"Duplicate capability: {name}")
                group.update(values)
            self.items[name] = module
        for module in self.items.values():
            if module.startup:
                module.startup(self.services)

    def sync(self):
        return {
            name: m.sync()
            for name, m in sorted(
                self.items.items(), key=lambda pair: pair[1].sync_order
            )
            if m.sync
        }

    def close(self):
        for module in reversed(list(self.items.values())):
            if module.shutdown:
                module.shutdown()
