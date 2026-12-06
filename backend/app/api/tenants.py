from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def ensure_tenant(connection: AsyncConnection, tenant_id: str) -> None:
    """Tenants come from the identity provider; create the row the first time one writes."""
    await connection.execute(
        text("INSERT INTO tenants (id, name) VALUES (:id, :id) ON CONFLICT (id) DO NOTHING"),
        {"id": tenant_id},
    )
