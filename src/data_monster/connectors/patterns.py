"""Shared regular expressions for structural heuristics."""

from __future__ import annotations

import re

#: Column names that usually carry an update or event timestamp.
WATERMARK_NAME = re.compile(
    r"(?i)(^|_)("
    r"updated_at|updated|modified_at|modified|last_modified|last_updated|"
    r"created_at|created|inserted_at|inserted|event_time|ingested_at|"
    r"ingest_time|change_time|occurred_at|ts"
    r")($|_)"
)

#: Native types that behave like a point in time.
TEMPORAL_TYPE = re.compile(r"(?i)(timestamp|datetime|date|time)")

#: Values that look numeric.
NUMERIC_TEXT = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
