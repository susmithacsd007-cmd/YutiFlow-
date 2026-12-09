"""Serialize payload-bound retries and record effects in the caller's transaction."""

import hashlib
import json

from fastapi.encoders import jsonable_encoder
from sqlalchemy import text


class IdempotencyConflict(Exception):
    pass


def _execute(db, sql, params):
    return db.execute(text(sql), params)


def replay(db, params, actor, action, key, payload):
    scope = f"yukti:order:{actor.shg_id}:{actor.user_id}:{action}:{key}"
    _execute(db, "SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))", {"scope": scope})
    signature = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    metadata = {**params, "actor": actor.user_id, "action": action, "key": key}
    existing = _execute(db, """SELECT new_values FROM audit_events WHERE shg_id=:shg
                       AND actor_id=:actor AND action=:action AND new_values->>'key'=:key""", metadata).scalar_one_or_none()
    if existing and existing["signature"] != signature:
        raise IdempotencyConflict
    return existing, {**metadata, "signature": signature}


def record(db, params, row, response, *, entity='order'):
    snapshot = json.dumps({"key": params["key"], "signature": params["signature"], "response": jsonable_encoder(response)})
    _execute(db, """INSERT INTO audit_events(shg_id,actor_id,order_id,action,entity_type,entity_id,new_values)
                   VALUES (:shg,:actor,:order_id,:action,:entity,:id,CAST(:snapshot AS jsonb))""",
            {**params, "id": row, "order_id": row if entity=="order" else None, "entity": entity, "snapshot": snapshot})


