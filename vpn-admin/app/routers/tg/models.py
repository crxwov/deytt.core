"""Pydantic-модели запросов веб-кабинета."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

class TgAuthBody(BaseModel):
    init_data: str = Field(max_length=8000)


class TurnstileVerifyBody(BaseModel):
    response: str = Field(min_length=1, max_length=2048)


class TgWidgetAuthBody(BaseModel):
    id: int
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    username: Optional[str] = None
    photo_url: Optional[str] = None
    auth_date: int
    hash: str


class TgWebAuthBody(BaseModel):
    provider: str = "google"
    email: str = Field(min_length=3, max_length=255)
    id_token: str = Field(min_length=1, max_length=8192)
    name: Optional[str] = None
    avatar: Optional[str] = None


class CheckoutBody(BaseModel):
    method: str = "stars"  # stars | platega
    kind: str  # preset | custom | add_time | add_devices | proxy | upgrade
    plan: Optional[str] = None
    devices: Optional[int] = Field(default=None, ge=1, le=30)
    months: Optional[int] = Field(default=None, ge=0, le=36)
    extra: Optional[int] = Field(default=None, ge=0, le=30)
    proxy_gb: int = Field(default=0, ge=0, le=200, multiple_of=10)
    awg_extra_gb: int = Field(default=0, ge=0, le=200, multiple_of=10)
    email: Optional[str] = None
    promo_code: Optional[str] = None


class PromoBody(BaseModel):
    code: str = Field(min_length=1, max_length=80)


class SettingsBody(BaseModel):
    lang: Optional[str] = Field(default=None, min_length=2, max_length=5)
    theme: Optional[str] = Field(default=None, min_length=6, max_length=6)


class SupportBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    category: str = "other"
    protocol: Optional[str] = None


class SupportMessageBody(BaseModel):
    ticket_id: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=4000)


class SupportCloseBody(BaseModel):
    ticket_id: int = Field(ge=1)


class KeysResetBody(BaseModel):
    scope: str = "all"  # all | happ | awg


class HappDeviceRevokeBody(BaseModel):
    device_id: int = Field(ge=1)


class EmailSendCodeBody(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    purpose: str = "login"  # login | link


class EmailVerifyCodeBody(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    code: str = Field(min_length=4, max_length=16)
    purpose: str = "login"  # login | link

