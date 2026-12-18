"""Visibility of atoms in an already owner-scoped database."""

import json
from ..core import DEMO_FACTS

_DEMO_TEXT = frozenset(row[0] for row in DEMO_FACTS)


def _parent_fact_id(raw):
    try:
        metadata = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        return None
    value = metadata.get('parent_fact_id') if isinstance(metadata, dict) else None
    return value if type(value) is int and 0 < value < 2**63 else None


def register_scope(conn):
    conn.create_function('parent_fact_id', 1, _parent_fact_id, deterministic=True)
    conn.create_function('legacy_demo', 1, _DEMO_TEXT.__contains__, deterministic=True)


# f is the atom under consideration. Document bodies serve as audit data only.
VISIBLE_ATOM = """(
    f.category IS NOT 'legacy_document' AND f.source IS NOT 'livingmemory.document'
    AND (f.source IS NOT 'plugin' OR NOT legacy_demo(f.content))
    AND (f.source IS NOT 'livingmemory.atom' OR EXISTS (
        SELECT 1 FROM facts parent WHERE parent.id = parent_fact_id(f.metadata)
        AND parent.category = 'legacy_document' AND parent.source = 'livingmemory.document'
        AND (parent.status = 'archived' OR (parent.status = 'active' AND parent.valid_to IS NULL))
    ))
)"""
