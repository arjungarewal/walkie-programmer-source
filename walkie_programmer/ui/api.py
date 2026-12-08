"""How the Windows screens call the shared radio API: parsed results out, one error type in.

``call("radio_page", radio_id)`` runs ``radio_api.radio_page`` and returns the parsed JSON. A refusal the core
raises on purpose (``UserError``) becomes ``ApiError(code, message)`` with the core's sentence; anything else is a
bug: it is written to the logs folder and shown as one plain sentence, never as Python text.
"""
from __future__ import annotations

import json
import logging
import traceback
from datetime import datetime

from .. import android_api, paths, radio_api
from ..core.errors import UserError
from . import texts

log = logging.getLogger(__name__)

# the calls that answer with JSON; every other call answers with a plain value (a sentence, a path, a count)
JSON_CALLS = frozenset({
    "init", "read", "assign", "unassigned", "write", "radios", "radio_page", "edit_channel", "bulk_edit",
    "move_channels", "copy_preview", "copy_apply", "copy_targets", "plans", "plan_page", "plan_load_preview",
    "plan_load_apply", "plan_from_radio", "plan_import", "open_file", "import_csv", "import_package", "find_saved",
    "other_backups", "adopt_other", "describe_saved"})
INTERNAL = "internal"


class ApiError(Exception):
    """A failure to show the user: ``code`` to branch on, ``message`` to show as it is."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    @property
    def cancelled(self) -> bool:
        return self.code == "cancelled"


def init() -> None:
    radio_api.init(str(paths.APP_DIR))


def call(name: str, *args, **kwargs):
    try:
        result = getattr(radio_api, name)(*args, **kwargs)
    except UserError as e:
        raise ApiError(e.code, e.message) from None
    except Exception:  # noqa: BLE001 - a bug: keep the details for the developer, not for the screen
        _record(name)
        raise ApiError(INTERNAL, texts.INTERNAL_TEXT) from None
    return json.loads(result) if name in JSON_CALLS else result


def dumps(value) -> str:
    return json.dumps(value)


def models() -> dict:
    """The picker's lists: {"auto", "native", "lab", "vendors"}."""
    return json.loads(android_api.list_models())


def experimental_warning(model: str) -> str:
    """A CHIRP driver's own caution before the first write, or ""."""
    try:
        return android_api.experimental_warning(model) or ""
    except Exception:  # noqa: BLE001 - a missing warning must not stop a write
        return ""


def _record(name: str) -> None:
    try:
        paths.LOGS.mkdir(parents=True, exist_ok=True)
        with open(paths.LOGS / "app-errors.log", "a", encoding="utf-8") as f:
            f.write(f"\n--- {datetime.now().isoformat(timespec='seconds')} radio_api.{name}\n{traceback.format_exc()}")
    except OSError:
        log.exception("radio_api.%s failed and the error could not be written to the logs folder", name)
