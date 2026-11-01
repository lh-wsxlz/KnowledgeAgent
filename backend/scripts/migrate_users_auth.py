import asyncio

from sqlalchemy import text

from app.database import engine, init_db


async def migrate() -> None:
    await init_db()
    async with engine.begin() as connection:
        result = await connection.execute(
            text(
                """
                SELECT COLUMN_NAME
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'users'
                """
            )
        )
        columns = {row[0] for row in result}

        if "is_admin" not in columns:
            await connection.execute(
                text(
                    "ALTER TABLE users "
                    "ADD COLUMN is_admin TINYINT(1) NOT NULL DEFAULT 0"
                )
            )
        if "is_active" not in columns:
            await connection.execute(
                text(
                    "ALTER TABLE users "
                    "ADD COLUMN is_active TINYINT(1) NOT NULL DEFAULT 1"
                )
            )

        await connection.execute(
            text(
                "ALTER TABLE users "
                "MODIFY COLUMN email_verified TINYINT(1) NOT NULL DEFAULT 0"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE users "
                "MODIFY COLUMN email VARCHAR(255) NOT NULL"
            )
        )

    await engine.dispose()
    print("users table migration: OK")


if __name__ == "__main__":
    asyncio.run(migrate())
