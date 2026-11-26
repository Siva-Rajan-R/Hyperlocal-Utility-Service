from typing import Annotated, Optional, List
from fastapi import APIRouter, Depends, Query, Body
from pydantic import BaseModel
from infras.primary_db.main import get_pg_async_session, AsyncSession
from ...handlers.shop_categories_handler import ShopCategoryHandler
from schemas.v1.request_schemas.shop_category_schema import CreateShopCategorySchema, UpdateShopCategorySchema, DeleteShopCategorySchema, GetShopCategorySchema

class SyncShopCategoriesBody(BaseModel):
    categories: Optional[List[str]] = None

router = APIRouter(
    tags=["Shop Category CRUD"],
    prefix='/shop-categories'
)

PG_SESSION = Annotated[AsyncSession, Depends(get_pg_async_session)]

@router.get('/predefined')
async def get_predefined_shop_categories(session: PG_SESSION):
    return await ShopCategoryHandler(session=session).get_predefined_shop_categories()

@router.post('')
async def create(data: CreateShopCategorySchema, session: PG_SESSION):
    return await ShopCategoryHandler(session=session).create(data=data)

@router.post('/{shop_id}')
@router.put('/{shop_id}')
@router.post('/sync/{shop_id}')
@router.put('/sync/{shop_id}')
async def init_categories(
    shop_id: str,
    session: PG_SESSION,
    categories: Optional[List[str]] = Query(None),
    body: Optional[SyncShopCategoriesBody] = None
):
    final_categories = categories or (body.categories if body else None)
    return await ShopCategoryHandler(session=session).init_categories(shop_id=shop_id, categories=final_categories)

@router.put('')
async def update(data: UpdateShopCategorySchema, session: PG_SESSION):
    return await ShopCategoryHandler(session=session).update(data=data)

@router.delete('')
async def delete(session: PG_SESSION, data: DeleteShopCategorySchema = Depends()):
    return await ShopCategoryHandler(session=session).delete(data=data)

@router.get('')
async def get(session: PG_SESSION, data: GetShopCategorySchema = Depends()):
    return await ShopCategoryHandler(session=session).get(data=data)

@router.get('/by/id/{shop_id}/{id}')
async def get_byid(shop_id: str, id: str, session: PG_SESSION):
    return await ShopCategoryHandler(session=session).getby_id(id=id, shop_id=shop_id)
