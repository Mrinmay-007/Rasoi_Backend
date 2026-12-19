"""Categories and dishes (menu management)."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import Category, Dish
from database.session import get_db, get_read_db
from share.cache import clear_public_caches
from share.config import get_settings
from share.media import detect_image_ext

from ..schemas import CategoryIn, CategoryOut, CategoryPatch, DishIn, DishOut, DishPatch
from ..security import require
from ..services.audit import record
from ..services.media import delete_uploaded, save_dish_image

router = APIRouter(prefix="/api/v1", tags=["menu-admin"])


def _category_or_404(db: Session, cid: int | None) -> None:
    if cid is not None and db.get(Category, cid) is None:
        raise HTTPException(422, "Unknown category")


# ---------- categories ----------
@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: Session = Depends(get_read_db), _=Depends(require("dishes:read"))):
    return db.scalars(select(Category).order_by(Category.sort_order, Category.id)).all()


@router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(body: CategoryIn, db: Session = Depends(get_db), admin=Depends(require("dishes:write"))):
    cat = Category(**body.model_dump())
    db.add(cat)
    try:
        db.flush()
        record(db, admin.username, "category.create", "category", cat.id, name=cat.name)
        db.commit()
        clear_public_caches()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A category with this name or slug already exists")
    return cat


@router.patch("/categories/{cid}", response_model=CategoryOut)
def update_category(cid: int, body: CategoryPatch, db: Session = Depends(get_db),
                    admin=Depends(require("dishes:write"))):
    cat = db.get(Category, cid)
    if cat is None:
        raise HTTPException(404, "Category not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(cat, k, v)
    try:
        db.flush()
        record(db, admin.username, "category.update", "category", cid, fields=sorted(body.model_dump(exclude_unset=True)))
        db.commit()
        clear_public_caches()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A category with this name or slug already exists")
    return cat


@router.delete("/categories/{cid}", status_code=204)
def delete_category(cid: int, db: Session = Depends(get_db), admin=Depends(require("dishes:write"))):
    """Dishes in the category are kept and become uncategorised (category_id is set to NULL by the database)."""
    cat = db.get(Category, cid)
    if cat is None:
        raise HTTPException(404, "Category not found")
    db.delete(cat)
    record(db, admin.username, "category.delete", "category", cid, name=cat.name)
    db.commit()
    clear_public_caches()


# ---------- dishes ----------
@router.get("/dishes", response_model=list[DishOut])
def list_dishes(include_archived: bool = False, db: Session = Depends(get_read_db), _=Depends(require("dishes:read"))):
    q = select(Dish).order_by(Dish.sort_order, Dish.id)
    if not include_archived:
        q = q.where(Dish.archived_at.is_(None))
    return db.scalars(q).all()


@router.post("/dishes", response_model=DishOut, status_code=201)
def create_dish(body: DishIn, db: Session = Depends(get_db), admin=Depends(require("dishes:write"))):
    _category_or_404(db, body.category_id)
    dish = Dish(**body.model_dump())
    db.add(dish)
    db.flush()
    record(db, admin.username, "dish.create", "dish", dish.id, name=dish.name)
    db.commit()
    clear_public_caches()
    return dish


@router.patch("/dishes/{dish_id}", response_model=DishOut)
def update_dish(dish_id: int, body: DishPatch, db: Session = Depends(get_db), admin=Depends(require("dishes:write"))):
    dish = db.get(Dish, dish_id)
    if dish is None or dish.archived_at is not None:
        raise HTTPException(404, "Dish not found")
    data = body.model_dump(exclude_unset=True)
    _category_or_404(db, data.get("category_id"))
    for k, v in data.items():
        setattr(dish, k, v)
    record(db, admin.username, "dish.update", "dish", dish_id, fields=sorted(data))
    db.commit()
    clear_public_caches()
    return dish


@router.post("/dishes/{dish_id}/image", response_model=DishOut)
def upload_dish_image(dish_id: int, file: UploadFile = File(...), db: Session = Depends(get_db),
                      admin=Depends(require("dishes:write"))):
    if db.get(Dish, dish_id) is None:
        raise HTTPException(404, "Dish not found")
    db.rollback()  # end the transaction: no database connection is held while the photo uploads
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Image is larger than {get_settings().max_upload_mb} MB")
    ext = detect_image_ext(data)  # checked from the bytes, not the filename
    if ext is None:
        raise HTTPException(415, "Only JPG, PNG or WebP images are allowed")
    new_image = save_dish_image(data, ext)  # slow network call, outside any transaction
    dish = db.get(Dish, dish_id)
    if dish is None:  # removed while the photo was uploading
        delete_uploaded(new_image)
        raise HTTPException(404, "Dish not found")
    old = dish.image
    dish.image = new_image
    record(db, admin.username, "dish.image", "dish", dish_id)
    db.commit()
    clear_public_caches()
    delete_uploaded(old)
    return dish


@router.delete("/dishes/{dish_id}", status_code=204)
def archive_dish(dish_id: int, db: Session = Depends(get_db), admin=Depends(require("dishes:write"))):
    """Archive, not delete: past orders keep their snapshot and the dish stops appearing on the menu."""
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise HTTPException(404, "Dish not found")
    dish.archived_at = datetime.now(timezone.utc)
    dish.is_available = False
    dish.is_featured = False
    record(db, admin.username, "dish.archive", "dish", dish_id)
    db.commit()
    clear_public_caches()
    return Response(status_code=204)


@router.post("/dishes/{dish_id}/restore", response_model=DishOut)
def restore_dish(dish_id: int, db: Session = Depends(get_db), admin=Depends(require("dishes:write"))):
    """Un-archive a removed dish. It comes back unavailable so the owner decides when it goes on the menu."""
    dish = db.get(Dish, dish_id)
    if dish is None or dish.archived_at is None:
        raise HTTPException(404, "Removed dish not found")
    dish.archived_at = None
    record(db, admin.username, "dish.restore", "dish", dish_id)
    db.commit()
    clear_public_caches()
    return dish
