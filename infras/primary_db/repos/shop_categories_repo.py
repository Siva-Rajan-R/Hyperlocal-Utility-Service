from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, insert, or_, and_
from hyperlocal_platform.core.decorators.db_session_handler_dec import start_db_transaction
from ..models.shop_categories import ShopCategories
from schemas.v1.db_schemas.shop_category_schema import CreateShopCategoryDbSchema, UpdateShopCategoryDbSchema
from schemas.v1.request_schemas.shop_category_schema import GetShopCategorySchema, DeleteShopCategorySchema
from typing import Optional,List


class ShopCategoryRepo:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.cols = (
            ShopCategories.id,
            ShopCategories.shop_id,
            ShopCategories.name,
            ShopCategories.description,
            ShopCategories.is_default,
            ShopCategories.is_active,
            ShopCategories.created_at,
            ShopCategories.updated_at
        )

    @start_db_transaction
    async def create(self, data: CreateShopCategoryDbSchema):
        stmt = insert(ShopCategories).values(**data.model_dump(mode="json")).returning(*self.cols)
        res = (await self.session.execute(stmt)).mappings().one_or_none()
        return res

    @start_db_transaction
    async def create_bulk(self, data: List[ShopCategories]):
        self.session.add_all(data)
        return True

    @start_db_transaction
    async def update(self, data: UpdateShopCategoryDbSchema):
        stmt = (
            update(ShopCategories)
            .where(
                and_(
                    ShopCategories.id == data.id,
                    ShopCategories.shop_id == data.shop_id,
                    ShopCategories.is_default == False
                )
            )
            .values(**data.model_dump(mode="json", exclude_none=True, exclude_unset=True))
            .returning(*self.cols)
        )
        return (await self.session.execute(stmt)).mappings().one_or_none()

    @start_db_transaction
    async def delete(self, data: DeleteShopCategorySchema):
        stmt = (
            delete(ShopCategories)
            .where(
                and_(
                    ShopCategories.id == data.id,
                    ShopCategories.shop_id == data.shop_id,
                    ShopCategories.is_default == False
                )
            )
            .returning(*self.cols)
        )
        return (await self.session.execute(stmt)).mappings().one_or_none()

    @start_db_transaction
    async def delete_by_id(self, id: str, shop_id: str):
        stmt = (
            delete(ShopCategories)
            .where(
                and_(
                    ShopCategories.id == id,
                    ShopCategories.shop_id == shop_id,
                )
            )
            .returning(*self.cols)
        )
        return (await self.session.execute(stmt)).mappings().one_or_none()

    @start_db_transaction
    async def delete_bulk_by_ids(self, ids: List[str], shop_id: str):
        if not ids:
            return True
        stmt = (
            delete(ShopCategories)
            .where(
                and_(
                    ShopCategories.id.in_(ids),
                    ShopCategories.shop_id == shop_id,
                )
            )
        )
        await self.session.execute(stmt)
        return True

    async def get(self, data: GetShopCategorySchema):
        cursor = (data.offset - 1) * data.limit
        is_active_val = data.is_active if data.is_active is not None else True
        stmt = (
            select(*self.cols)
            .where(
                and_(
                    or_(
                        ShopCategories.shop_id == data.shop_id,
                        ShopCategories.shop_id == "DEFAULT"
                    ),
                    ShopCategories.is_active == is_active_val
                )
            )
            .order_by(ShopCategories.is_default.desc(), ShopCategories.created_at.desc(), ShopCategories.name.asc())
        )
        res = (await self.session.execute(stmt)).mappings().all()

        # Deduplicate by name (case-insensitive), prioritizing shop-specific categories over DEFAULT templates
        seen_names = set()
        unique_results = []
        for r in res:
            name_key = str(r["name"] or "").strip().lower()
            if name_key and name_key not in seen_names:
                seen_names.add(name_key)
                unique_results.append(r)

        return unique_results[cursor : cursor + data.limit] if data.limit else unique_results

    async def get_by_shop_only(self, shop_id: str):
        stmt = (
            select(*self.cols)
            .where(
                and_(
                    ShopCategories.shop_id == shop_id,
                    ShopCategories.is_active == True
                )
            )
            .order_by(ShopCategories.name.asc())
        )
        return (await self.session.execute(stmt)).mappings().all()

    async def getby_id(self, id: str, shop_id: str):
        stmt = (
            select(*self.cols)
            .where(
                and_(
                    ShopCategories.id == id,
                    or_(
                        ShopCategories.shop_id == shop_id,
                        ShopCategories.shop_id == "DEFAULT"
                    )
                )
            )
        )
        return (await self.session.execute(stmt)).mappings().one_or_none()

    async def get_by_name(self, shop_id: str, name: str):
        from sqlalchemy import func
        stmt = (
            select(*self.cols)
            .where(
                and_(
                    ShopCategories.shop_id == shop_id,
                    func.lower(ShopCategories.name) == name.lower()
                )
            )
        )
        return (await self.session.execute(stmt)).mappings().one_or_none()
