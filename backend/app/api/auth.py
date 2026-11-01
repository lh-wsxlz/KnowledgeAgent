from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from jwt.exceptions import InvalidTokenError
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_current_user
from app.config import settings
from app.database import get_db
from app.models.users import User
from app.schemas.users import LoginRequest, UserCreate, UserOut
from app.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


router = APIRouter(prefix="/auth", tags=["auth"])

# 登录/刷新成功时写入两个Cookie:
# access_token: 短时间访问凭证, 当前默认 15 分钟  前端每次调用受保护 API 时必须携带的凭证
# refresh_token: 长时间刷新凭证, 默认 7 天   AccessToken 过期后，静默地向认证服务器换取一个新的 AccessToken，不需要用户再次输入密码

# 如果只有一个长期有效的 token，一旦它泄露，攻击者就能在很长时间内畅通无阻。双 token 
# 机制把风险拆开了：AccessToken 虽然暴露面广（每次请求都带），但很快失效；RefreshToken 
# 暴露面窄（只发给刷新端点），但有效期长，因此可以施加更严格的安全措施（如 HttpOnly Cookie、
# 轮换机制）

def set_auth_cookies(response: Response, user_id: int) -> None:
    response.set_cookie(
        settings.ACCESS_COOKIE_NAME,
        create_access_token(user_id),
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        httponly=True, # JavaScript 无法读取
        secure=settings.COOKIE_SECURE, # 生产环境 HTTPS 时应设置为 True
        samesite="lax",  # 降低跨站请求伪造风险
        path="/",
    )

    response.set_cookie(
        settings.REFRESH_COOKIE_NAME,
        create_refresh_token(user_id),
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        path="/api/auth",
    )

# 退出登录时删除两个Cookie
def clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(settings.ACCESS_COOKIE_NAME, path="/")
    response.delete_cookie(settings.REFRESH_COOKIE_NAME, path="/api/auth")

# 注册
@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
) -> User:

    # 是否存在使用的 用户名/邮箱
    existing = await db.scalar(
        select(User).where(
            or_(User.email == payload.email, User.username == payload.username)
        )
    )
    if existing:
        detail = "邮箱已注册" if existing.email == payload.email else "用户名已存在"
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)

    # 创建用户模型
    user = User(
        email=payload.email,
        username=payload.username,
        password_hash=await run_in_threadpool(hash_password, payload.password),
    )
    # 添加到数据库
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

# 登录
@router.post("/login", response_model=UserOut) # 返回给前端的 JSON 结构 user 会序列化成 UserOut
async def login(
    payload: LoginRequest, # 前端发给后端的请求体, 内容为 前端调用 POST/login 时的JSON 数据
    response: Response,    # 后端用来设置 响应头/状态码的响应对象(修改响应元信息)
    db: AsyncSession = Depends(get_db),
) -> User:
    user = await db.scalar(select(User).where(User.email == payload.email))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在"
        )
    password_ok = await run_in_threadpool(
        verify_password,
        payload.password,
        user.password_hash,
    )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账号被禁用",
        )
    
    if not password_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="邮箱或密码错误",
        )

    set_auth_cookies(response, user.id) # 虽然没有返回值,修改了response内部的状态(往响应头追加了Set-Cookie)
    return user # 响应体   安全的用户信息

# access_token过期后, 前端调用该接口
# 从 cookies 读取 Refresh Token
# 验证签名, 有效期和Token 类型
# 确认用户仍然存在/未封禁
# 重新签发两个token
@router.post("/refresh", response_model=UserOut)
async def refresh(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> User:
    token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="刷新登录状态已失效",
        )

    try:
        user_id = decode_token(token, "refresh") # 类型校验, 防止RefreshToken 直接当成 AccessToken
    except InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="刷新登录状态已失效",
        )

    user = await db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在或已停用",
        )

    set_auth_cookies(response, user.id)
    return user

# 登出 删除两个鉴权 Cookie 返回 204 No Content
@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response) -> None:
    clear_auth_cookies(response)


# 返回当前用户
@router.get("/me", response_model=UserOut)
async def read_current_user(
    user: User = Depends(get_current_user),
) -> User:
    return user
