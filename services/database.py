"""
Multi-tenant DB manager for HRD (stancl/tenancy).

- Central: hrd_central.tenants (id string, status active/suspended)
- Tenant DB name: {TENANCY_DATABASE_PREFIX}{tenant_id}
- Face data: face_enrollments (employee_id → employees.id)
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import aiomysql
import redis.asyncio as redis

from services.config import settings

FACE_ENROLLMENTS_DDL = """
CREATE TABLE IF NOT EXISTS `face_enrollments` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    `employee_id` BIGINT UNSIGNED NOT NULL,
    `label` VARCHAR(255) NOT NULL,
    `face_encoding` JSON NOT NULL,
    `status` ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
    `created_at` TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
    `updated_at` TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY `face_enrollments_employee_id_unique` (`employee_id`),
    INDEX `idx_face_enrollments_status` (`status`),
    CONSTRAINT `face_enrollments_employee_id_foreign`
        FOREIGN KEY (`employee_id`) REFERENCES `employees` (`id`)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


@dataclass
class TenantConfig:
    """Resolved tenant connection info."""

    id: str
    name: str
    db_name: str
    status: str


class TenantManager:
    """Central + per-tenant pools with Redis caching."""

    _instance: Optional["TenantManager"] = None
    _gateway_pool: Optional[aiomysql.Pool] = None
    _tenant_pools: Dict[str, aiomysql.Pool] = {}
    _redis: Optional[redis.Redis] = None
    _ensured_tables: set[str] = set()

    def __new__(cls) -> "TenantManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def tenant_db_name(self, tenant_id: str) -> str:
        return f"{settings.TENANCY_DATABASE_PREFIX}{tenant_id}"

    async def initialize(self) -> None:
        if self._gateway_pool is None:
            self._gateway_pool = await aiomysql.create_pool(
                host=settings.DB_HOST,
                port=settings.DB_PORT,
                user=settings.DB_USERNAME,
                password=settings.DB_PASSWORD,
                db=settings.DB_DATABASE,
                autocommit=True,
                minsize=1,
                maxsize=10,
            )

        if self._redis is None:
            self._redis = redis.Redis(
                host=settings.REDIS_HOST,
                port=settings.REDIS_PORT,
                db=settings.REDIS_DB,
                password=settings.REDIS_PASSWORD,
                decode_responses=True,
            )

    async def close(self) -> None:
        if self._gateway_pool:
            self._gateway_pool.close()
            await self._gateway_pool.wait_closed()
            self._gateway_pool = None

        for pool in self._tenant_pools.values():
            pool.close()
            await pool.wait_closed()
        self._tenant_pools.clear()
        self._ensured_tables.clear()

        if self._redis:
            await self._redis.close()
            self._redis = None

    async def get_tenant_config(self, tenant_id: str) -> Optional[TenantConfig]:
        await self.initialize()

        cache_key = f"hrd:face:tenant:config:{tenant_id}"
        cached = await self._redis.get(cache_key)
        if cached:
            return TenantConfig(**json.loads(cached))

        async with self._gateway_pool.acquire() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id, name, status FROM tenants WHERE id = %s AND status = 'active'",
                    (tenant_id,),
                )
                row = await cursor.fetchone()

        if not row:
            return None

        config = TenantConfig(
            id=str(row["id"]),
            name=row["name"] or str(row["id"]),
            db_name=self.tenant_db_name(str(row["id"])),
            status=row["status"],
        )

        await self._redis.setex(
            cache_key,
            settings.TENANT_CACHE_TTL,
            json.dumps(config.__dict__),
        )
        return config

    async def get_tenant_pool(self, tenant_id: str) -> Optional[aiomysql.Pool]:
        if tenant_id in self._tenant_pools:
            return self._tenant_pools[tenant_id]

        config = await self.get_tenant_config(tenant_id)
        if not config:
            return None

        pool = await aiomysql.create_pool(
            host=settings.TENANT_DB_HOST,
            port=settings.TENANT_DB_PORT,
            user=settings.TENANT_DB_USERNAME,
            password=settings.TENANT_DB_PASSWORD or "",
            db=config.db_name,
            autocommit=True,
            minsize=1,
            maxsize=5,
        )
        self._tenant_pools[tenant_id] = pool
        return pool

    @asynccontextmanager
    async def get_tenant_connection(self, tenant_id: str):
        pool = await self.get_tenant_pool(tenant_id)
        if not pool:
            raise ValueError(f"Tenant {tenant_id} not found or inactive")

        async with pool.acquire() as conn:
            yield conn

    async def ensure_face_enrollments_table(self, tenant_id: str) -> None:
        if tenant_id in self._ensured_tables:
            return

        async with self.get_tenant_connection(tenant_id) as conn:
            async with conn.cursor() as cursor:
                await cursor.execute(FACE_ENROLLMENTS_DDL)

        self._ensured_tables.add(tenant_id)

    async def get_employee(self, tenant_id: str, employee_id: int) -> Optional[Dict[str, Any]]:
        """Load employee from tenant DB (active, not soft-deleted)."""
        await self.initialize()
        async with self.get_tenant_connection(tenant_id) as conn:
            async with conn.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id, name, employee_code, status "
                    "FROM employees "
                    "WHERE id = %s AND deleted_at IS NULL",
                    (employee_id,),
                )
                row = await cursor.fetchone()
        return row

    async def get_enrollments(self, tenant_id: str) -> List[Dict[str, Any]]:
        await self.initialize()
        await self.ensure_face_enrollments_table(tenant_id)

        cache_key = f"hrd:face:tenant:{tenant_id}:enrollments"
        cached = await self._redis.get(cache_key)
        if cached:
            return json.loads(cached)

        async with self.get_tenant_connection(tenant_id) as conn:
            async with conn.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id, employee_id, label, face_encoding, status, created_at "
                    "FROM face_enrollments WHERE status = 'active'"
                )
                rows = await cursor.fetchall()

        enrollments = []
        for row in rows:
            encoding = row["face_encoding"]
            if isinstance(encoding, str):
                encoding = json.loads(encoding)
            enrollments.append(
                {
                    "id": row["id"],
                    "employee_id": row["employee_id"],
                    "label": row["label"],
                    "encoding": encoding,
                    "status": row["status"],
                    "created_at": str(row["created_at"]) if row["created_at"] else None,
                }
            )

        await self._redis.setex(
            cache_key,
            settings.ENCODING_CACHE_TTL,
            json.dumps(enrollments),
        )
        return enrollments

    async def get_employee_enrollment(
        self, tenant_id: str, employee_id: int
    ) -> Optional[Dict[str, Any]]:
        await self.initialize()
        await self.ensure_face_enrollments_table(tenant_id)

        cache_key = f"hrd:face:tenant:{tenant_id}:employee:{employee_id}:enrollment"
        cached = await self._redis.get(cache_key)
        if cached:
            return json.loads(cached)

        async with self.get_tenant_connection(tenant_id) as conn:
            async with conn.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id, employee_id, label, face_encoding, status, created_at "
                    "FROM face_enrollments "
                    "WHERE employee_id = %s AND status = 'active' "
                    "ORDER BY created_at DESC LIMIT 1",
                    (employee_id,),
                )
                row = await cursor.fetchone()

        if not row:
            return None

        encoding = row["face_encoding"]
        if isinstance(encoding, str):
            encoding = json.loads(encoding)

        enrollment = {
            "id": row["id"],
            "employee_id": row["employee_id"],
            "label": row["label"],
            "encoding": encoding,
            "status": row["status"],
            "created_at": str(row["created_at"]) if row["created_at"] else None,
        }

        await self._redis.setex(
            cache_key,
            settings.ENCODING_CACHE_TTL,
            json.dumps(enrollment),
        )
        return enrollment

    async def add_enrollment(
        self,
        tenant_id: str,
        employee_id: int,
        label: str,
        face_encoding: List[float],
    ) -> Dict[str, Any]:
        await self.initialize()
        await self.ensure_face_enrollments_table(tenant_id)

        encoding_json = json.dumps(face_encoding)

        async with self.get_tenant_connection(tenant_id) as conn:
            async with conn.cursor() as cursor:
                await cursor.execute(
                    "DELETE FROM face_enrollments WHERE employee_id = %s",
                    (employee_id,),
                )
                await cursor.execute(
                    "INSERT INTO face_enrollments (employee_id, label, face_encoding, status) "
                    "VALUES (%s, %s, %s, 'active')",
                    (employee_id, label, encoding_json),
                )
                enrollment_id = cursor.lastrowid

        await self._redis.delete(f"hrd:face:tenant:{tenant_id}:enrollments")
        await self._redis.delete(f"hrd:face:tenant:{tenant_id}:employee:{employee_id}:enrollment")

        return {
            "id": enrollment_id,
            "employee_id": employee_id,
            "label": label,
            "tenant_id": tenant_id,
        }

    async def delete_enrollment(self, tenant_id: str, enrollment_id: int) -> bool:
        await self.initialize()
        await self.ensure_face_enrollments_table(tenant_id)

        async with self.get_tenant_connection(tenant_id) as conn:
            async with conn.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT employee_id FROM face_enrollments WHERE id = %s",
                    (enrollment_id,),
                )
                row = await cursor.fetchone()
                await cursor.execute(
                    "DELETE FROM face_enrollments WHERE id = %s",
                    (enrollment_id,),
                )
                affected = cursor.rowcount

        await self._redis.delete(f"hrd:face:tenant:{tenant_id}:enrollments")
        if row:
            await self._redis.delete(
                f"hrd:face:tenant:{tenant_id}:employee:{row['employee_id']}:enrollment"
            )

        return affected > 0

    async def delete_enrollment_by_employee(self, tenant_id: str, employee_id: int) -> bool:
        await self.initialize()
        await self.ensure_face_enrollments_table(tenant_id)

        async with self.get_tenant_connection(tenant_id) as conn:
            async with conn.cursor() as cursor:
                await cursor.execute(
                    "DELETE FROM face_enrollments WHERE employee_id = %s",
                    (employee_id,),
                )
                affected = cursor.rowcount

        await self._redis.delete(f"hrd:face:tenant:{tenant_id}:enrollments")
        await self._redis.delete(f"hrd:face:tenant:{tenant_id}:employee:{employee_id}:enrollment")
        return affected > 0

    async def invalidate_enrollment_cache(self, tenant_id: str) -> bool:
        await self.initialize()
        result = await self._redis.delete(f"hrd:face:tenant:{tenant_id}:enrollments")
        return result > 0

    async def invalidate_all_tenant_cache(self, tenant_id: str) -> Dict[str, Any]:
        await self.initialize()
        enrollment_result = await self._redis.delete(f"hrd:face:tenant:{tenant_id}:enrollments")
        config_result = await self._redis.delete(f"hrd:face:tenant:config:{tenant_id}")

        # Clear per-employee enrollment keys for this tenant (scan pattern)
        pattern = f"hrd:face:tenant:{tenant_id}:employee:*:enrollment"
        async for key in self._redis.scan_iter(match=pattern):
            await self._redis.delete(key)

        if tenant_id in self._tenant_pools:
            pool = self._tenant_pools.pop(tenant_id)
            pool.close()
            await pool.wait_closed()
        self._ensured_tables.discard(tenant_id)

        return {
            "enrollment_cache_cleared": enrollment_result > 0,
            "config_cache_cleared": config_result > 0,
            "tenant_id": tenant_id,
        }

    async def get_cache_status(self, tenant_id: str) -> Dict[str, Any]:
        await self.initialize()
        enrollment_cache = await self._redis.get(f"hrd:face:tenant:{tenant_id}:enrollments")
        config_cache = await self._redis.get(f"hrd:face:tenant:config:{tenant_id}")
        enrollment_ttl = await self._redis.ttl(f"hrd:face:tenant:{tenant_id}:enrollments")
        config_ttl = await self._redis.ttl(f"hrd:face:tenant:config:{tenant_id}")
        return {
            "tenant_id": tenant_id,
            "enrollment_cache_exists": enrollment_cache is not None,
            "enrollment_cache_ttl": enrollment_ttl if enrollment_ttl > 0 else None,
            "config_cache_exists": config_cache is not None,
            "config_cache_ttl": config_ttl if config_ttl > 0 else None,
            "connection_pool_active": tenant_id in self._tenant_pools,
            "db_name": self.tenant_db_name(tenant_id),
        }


tenant_manager = TenantManager()
