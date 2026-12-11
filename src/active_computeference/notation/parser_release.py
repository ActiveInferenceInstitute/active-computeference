"""Select the exact supported GNN parser and protect its declaration boundary."""

from dataclasses import dataclass
from importlib import import_module
from types import ModuleType


@dataclass(frozen=True)
class ParserRelease:
    commit: str
    version: str
    package: str

    def module(self, name: str) -> ModuleType:
        return import_module(f"active_computeference._vendor.{self.package}.{name}")


ACTIVE_RELEASE = ParserRelease("574a43ed25670d52e1e6c0a8418ab25cb2f47041", "6.0.0", "upstream_gnn_v6")
HISTORICAL_RELEASE = ParserRelease("494ccc1995f7817666da346cac319611c8f6823b", "4.1.0", "upstream_gnn")


def parser_release(commit: object) -> ParserRelease:
    """Resolve an exact revision, including the historical parser when installed."""
    if commit == ACTIVE_RELEASE.commit:
        return ACTIVE_RELEASE
    if commit == HISTORICAL_RELEASE.commit:
        try:
            HISTORICAL_RELEASE.module("parsers.markdown_parser")
        except ModuleNotFoundError as error:
            if error.name != "active_computeference._vendor.upstream_gnn":
                raise
            raise ValueError(
                "Use the matching private GNN 4.1.0 environment to replay this historical model"
            ) from error
        return HISTORICAL_RELEASE
    raise ValueError("Unrecognized GNN parser revision")


def conflicting_declaration_attributes(lines: list[str]) -> list[str]:
    """Guard against the released v6 reader's last-value-wins declarations."""
    conflicts = []
    for line in lines:
        head, start, body = line.partition("#")[0].partition("[")
        fields, end, _ = body.partition("]")
        if not (start and end):
            continue
        attributes = {}
        for field in fields.split(","):
            name, separator, value = field.partition("=")
            if not separator:
                continue
            name, value = name.strip(), value.strip()
            if name in attributes and attributes[name] != value:
                conflicts.append(f"Conflicting values for variable attribute '{name}' in '{head.strip()}'")
            attributes[name] = value
    return conflicts
