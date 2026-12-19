from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from database.models import SiteSetting
from database.session import get_db, get_read_db
from share.cache import clear_public_caches
from share.content import EDITABLE_KEYS, get_content

from ..schemas import SETTING_SCHEMAS
from ..security import require
from ..services.audit import record

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


@router.get("")
def get_all(db: Session = Depends(get_read_db), _=Depends(require("settings:write"))):
    content = get_content(db)
    return {k: content[k] for k in EDITABLE_KEYS}


@router.put("/{key}")
def put_setting(key: str, value: Any = Body(...), db: Session = Depends(get_db), admin=Depends(require("settings:write"))):
    if key not in EDITABLE_KEYS:
        raise HTTPException(404, "Unknown setting")
    try:
        clean = SETTING_SCHEMAS[key].dump_python(SETTING_SCHEMAS[key].validate_python(value), mode="json")
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False, include_input=False))
    row = db.get(SiteSetting, key)
    if row is None:
        db.add(SiteSetting(key=key, value=clean))
    else:
        row.value = clean
    record(db, admin.username, "setting.update", "setting", key)
    db.commit()
    clear_public_caches()
    return clean


@router.delete("/{key}", status_code=204)
def reset_setting(key: str, db: Session = Depends(get_db), admin=Depends(require("settings:write"))):
    row = db.get(SiteSetting, key)
    if row is not None:
        db.delete(row)
        record(db, admin.username, "setting.reset", "setting", key)
        db.commit()
        clear_public_caches()
    return Response(status_code=204)
