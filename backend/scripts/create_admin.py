import argparse
import asyncio

from sqlalchemy import or_, select

from app.database import async_session, engine, init_db
from app.models.users import User
from app.schemas.users import UserCreate
from app.security import hash_password


async def create_admin(email: str, username: str, password: str) -> None:
    payload = UserCreate(email=email, username=username, password=password)
    await init_db()

    async with async_session() as db:
        user = await db.scalar(
            select(User).where(
                or_(User.email == payload.email, User.username == payload.username)
            )
        )
        if user:
            user.email = payload.email
            user.username = payload.username
            user.password_hash = hash_password(payload.password)
            user.is_admin = True
            user.is_active = True
        else:
            user = User(
                email=payload.email,
                username=payload.username,
                password_hash=hash_password(payload.password),
                is_admin=True,
                is_active=True,
            )
            db.add(user)

        await db.commit()
        await db.refresh(user)
        print(f"管理员已就绪: id={user.id}, email={user.email}")

    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="创建或重置管理员账号")
    parser.add_argument("email")
    parser.add_argument("username")
    parser.add_argument("password")
    args = parser.parse_args()
    asyncio.run(create_admin(args.email, args.username, args.password))


if __name__ == "__main__":
    main()
