from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database.postgres import get_db
from app.auth.dependencies import get_current_user
from app.users.schemas import UserRegister, UserLogin, UserOut, TokenOut, TokenData, UserData, UserInfo
from app.users.service import create_user, authenticate_user, get_user_by_id

router = APIRouter(prefix="/users", tags=["用户管理"])


@router.post("/register", response_model=TokenOut)
async def register(body: UserRegister, db: AsyncSession = Depends(get_db)):
    if not settings.ALLOW_REGISTER:
        raise HTTPException(status_code=403, detail="注册功能已关闭，请联系管理员")
    try:
        user = await create_user(db, body.username, body.password)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    result = await authenticate_user(db, body.username, body.password)
    return TokenOut(
        code=200,
        data=TokenData(
            token=result["access_token"],
            user=UserInfo(
                id=user.id,
                username=user.username,
                is_admin=user.is_admin,
                created_at=user.created_at.isoformat() if user.created_at else "",
            ),
        ),
    )


@router.post("/login", response_model=TokenOut)
async def login(body: UserLogin, db: AsyncSession = Depends(get_db)):
    try:
        result = await authenticate_user(db, body.username, body.password)
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))
    user_info = result["user"]
    return TokenOut(
        code=200,
        data=TokenData(
            token=result["access_token"],
            user=UserInfo(
                id=user_info["id"],
                username=user_info["username"],
                is_admin=user_info["is_admin"],
                created_at="",
            ),
        ),
    )


@router.get("/me", response_model=UserOut)
async def me(current_user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    user = await get_user_by_id(db, current_user["sub"])
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    return UserOut(
        code=200,
        data=UserData(
            user=UserInfo(
                id=user.id,
                username=user.username,
                is_admin=user.is_admin,
                created_at=user.created_at.isoformat() if user.created_at else "",
            ),
        ),
    )
