from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_current_user, require_admin
from app.database import get_db
from app.models.users import User
from app.schemas.users import AdminUserCreate, UserOut, UserUpdate
from app.security import hash_password


router = APIRouter(prefix="/users", tags=["users"])

# 检查邮箱 用户名 是否被占用
async def ensure_available(
    db: AsyncSession,
    email: str,
    username: str,
    exclude_id: int | None = None,
) -> None:
    statement = select(User).where(
        or_(User.email == email, User.username == username)
    )
    if exclude_id is not None:
        statement = statement.where(User.id != exclude_id)
    existing = await db.scalar(statement)
    if existing:
        detail = "邮箱已使用" if existing.email == email else "用户名已存在"
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)

# 用户列表 只有管理员能用
@router.get("", response_model=list[UserOut])
async def list_users(
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[User]:
    result = await db.scalars(
        select(User).order_by(User.id.desc()).offset(offset).limit(limit)
    )
    return list(result)

# 创建用户 只有管理员能用
@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: AdminUserCreate,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> User:
    await ensure_available(db, payload.email, payload.username)
    user = User(
        email=payload.email,
        username=payload.username,
        password_hash=await run_in_threadpool(hash_password, payload.password),
        is_admin=payload.is_admin,
    )
    db.add(user)
    try:
        await db.commit()
        await db.refresh(user)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="邮箱或用户名已存在",
        )
    return user

# 管理员 按照id 查找用户 普通用户 查看自己
@router.get("/{user_id}", response_model=UserOut)
async def get_user(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    if not current_user.is_admin and current_user.id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问")
    return user

# 更新用户信息
@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int,
    payload: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    if not current_user.is_admin and current_user.id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权修改")

    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    privileged_fields = {"is_admin", "is_active"} & updates.keys()
    if privileged_fields and not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="只有管理员可以修改权限或账号状态",
        )

    if current_user.id == user.id:
        if updates.get("is_active") is False:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="不能停用自己的账号",
            )
        if updates.get("is_admin") is False and current_user.is_admin:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="不能取消自己的管理员权限",
            )

    email = updates.get("email", user.email)
    username = updates.get("username", user.username)
    await ensure_available(db, email, username, exclude_id=user.id)

    password = updates.pop("password", None)
    if password is not None:
        user.password_hash = await run_in_threadpool(hash_password, password)
    for field, value in updates.items():
        setattr(user, field, value)

    try:
        await db.commit()
        await db.refresh(user)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="邮箱或用户名已存在",
        )
    return user

# 删除用户
@router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_user(
    user_id: int,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> Response:
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    if user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="不能删除自己的账号",
        )

    if user.is_admin:
        admin_count = await db.scalar(
            select(func.count()).select_from(User).where(User.is_admin.is_(True))
        )
        if admin_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="不能删除最后一个管理员",
            )

    await db.delete(user)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
