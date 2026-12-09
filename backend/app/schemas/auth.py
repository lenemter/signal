from pydantic import EmailStr
from sqlmodel import SQLModel


class Token(SQLModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class LoginRequest(SQLModel):
    email: EmailStr
    password: str


class RefreshTokenRequest(SQLModel):
    refresh_token: str
