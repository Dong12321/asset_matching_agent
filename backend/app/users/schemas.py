from pydantic import BaseModel


class UserRegister(BaseModel):
    username: str
    password: str


class UserLogin(BaseModel):
    username: str
    password: str


class UserInfo(BaseModel):
    id: str
    username: str
    is_admin: bool
    created_at: str


class TokenData(BaseModel):
    token: str
    user: UserInfo


class TokenOut(BaseModel):
    code: int = 200
    data: TokenData


class UserData(BaseModel):
    user: UserInfo


class UserOut(BaseModel):
    code: int = 200
    data: UserData
