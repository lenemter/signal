from __future__ import annotations

import json
import logging
import time
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.concurrency import run_in_threadpool
from ytmusicapi import YTMusic
from ytmusicapi.auth.oauth import OAuthCredentials

from app.api.deps import get_current_active_user
from app.config import settings
from app.core.crypto import decrypt_secret, encrypt_secret
from app.database import get_db
from app.models.service_account import UserServiceAccount
from app.models.user import User
from app.schemas.common import ServiceName
from app.schemas.service import (
    ConnectServiceRequest,
    ServiceConnectionStatus,
    ServiceStatusRead,
    SpotifyOAuthConfigResponse,
    SpotifyOAuthExchangeRequest,
    SpotifyTokenResponse,
    ToggleServiceRequest,
    VkLoginRequest,
    YandexPollTokenRequest,
    YouTubeDeviceCodeRequest,
    YouTubeDeviceCodeResponse,
    YouTubePollTokenRequest,
)
from services.music.aggregator import aggregator
from services.music.dto import (
    SERVICE_CODE_MAP,
    SERVICE_NAME_MAP,
    Service,
)
from services.recommendations.service import invalidate_wave_cache

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/services", tags=["services"])

SUPPORTED_USER_SERVICES = [
    (Service.YANDEX, "ЯМ", "Яндекс Музыка"),
    (Service.YOUTUBE, "YT", "YouTube"),
    (Service.VK, "VK", "VK Музыка"),
    (Service.SPOTIFY, "SP", "Spotify"),
]


async def _upsert_service_account(
    db: AsyncSession,
    user_id: int,
    service: Service,
    *,
    is_active: bool,
    token: str | None = None,
    refresh_token: str | None = None,
    extra_data: str | None = None,
    account_name: str | None = None,
    account_id: str | None = None,
    overwrite_token: bool = True,
) -> UserServiceAccount:
    stmt = select(UserServiceAccount).where(
        UserServiceAccount.user_id == user_id,
        UserServiceAccount.service == service,
    )
    acc = (await db.exec(stmt)).first()

    enc_token = encrypt_secret(token)
    enc_refresh = encrypt_secret(refresh_token)
    enc_extra = encrypt_secret(extra_data)

    if not acc:
        acc = UserServiceAccount(
            user_id=user_id,
            service=service,
            is_active=is_active,
            token=enc_token,
            refresh_token=enc_refresh,
            extra_data=enc_extra,
            account_name=account_name,
            account_id=account_id,
        )
    else:
        if overwrite_token:
            acc.token = enc_token
        acc.refresh_token = enc_refresh or acc.refresh_token
        acc.extra_data = enc_extra or acc.extra_data
        acc.account_name = account_name or acc.account_name
        acc.account_id = account_id or acc.account_id
        acc.is_active = is_active

    db.add(acc)
    await invalidate_wave_cache(db, user_id)
    await db.commit()
    await db.refresh(acc)
    return acc


@router.get("", response_model=list[ServiceStatusRead])
async def list_services() -> list[ServiceStatusRead]:
    """Returns the list of music source services and their online availability status."""
    statuses = aggregator.get_services_status()
    return [ServiceStatusRead(**s) for s in statuses]


@router.get("/connections", response_model=list[ServiceConnectionStatus])
async def get_user_connections(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ServiceConnectionStatus]:
    """Returns account connection and activation status for each service for the current user."""
    stmt = select(UserServiceAccount).where(UserServiceAccount.user_id == current_user.id)
    res = await db.exec(stmt)
    accounts = {acc.service.value: acc for acc in res.all()}

    statuses: list[ServiceConnectionStatus] = []
    for s_enum, code, name in SUPPORTED_USER_SERVICES:
        acc = accounts.get(s_enum.value)
        is_connected = bool(acc and (acc.token or acc.extra_data))
        is_active = acc.is_active if acc else is_connected
        account_name = acc.account_name if acc else None
        account_id = acc.account_id if acc else None

        statuses.append(
            ServiceConnectionStatus(
                service=s_enum.value,
                code=code,
                name=name,
                connected=is_connected,
                is_active=is_active,
                account_name=account_name,
                account_id=account_id,
            )
        )

    return statuses


@router.post("/{service}/connect", response_model=ServiceConnectionStatus)
async def connect_service(
    service: ServiceName,
    req: ConnectServiceRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ServiceConnectionStatus:
    """Connect a user account to a music service (Yandex, YouTube, or VK)."""
    if service not in (Service.YANDEX, Service.YOUTUBE, Service.VK):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported service for linking: '{service}'. Supported: yandex, youtube, vk",
        )

    account_name: str | None = None
    account_id: str | None = None
    saved_token: str | None = req.token
    saved_extra_data: str | None = None

    # 1. Yandex Music validation
    if service == Service.YANDEX:
        if not req.token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Token is required to connect Yandex Music",
            )
        try:
            from yandex_music import Client

            def _validate_yandex():
                return Client(req.token).init()

            ym_client = await run_in_threadpool(_validate_yandex)
            if ym_client.me and ym_client.me.account:
                account_name = ym_client.me.account.full_name or ym_client.me.account.login
                account_id = str(ym_client.me.account.uid) if ym_client.me.account.uid else None
            else:
                account_name = "Яндекс Музыка"
        except Exception as e:  # noqa: BLE001
            logger.warning("Yandex token validation failed: %s", e)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Недействительный токен Яндекс Музыки: {e}",
            )

    # 2. YouTube Music validation
    elif service == Service.YOUTUBE:
        auth_payload = req.auth_json or req.token
        if not auth_payload and not (req.client_id and req.client_secret and req.refresh_token):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide 'token' / 'auth_json' or OAuth credentials to connect YouTube Music",
            )

        parsed_auth: Any = auth_payload
        if auth_payload:
            try:
                parsed_auth = json.loads(auth_payload)
            except (ValueError, TypeError):
                parsed_auth = auth_payload

        try:
            def _validate_youtube():
                return YTMusic(auth=parsed_auth).get_account_info()

            info = await run_in_threadpool(_validate_youtube)
            if not isinstance(info, dict) or not info.get("accountName"):
                raise ValueError("YouTube не вернул данные аккаунта — заголовки устарели или вход не выполнен")
            account_name = str(info.get("accountName"))
            saved_token = json.dumps(parsed_auth) if isinstance(parsed_auth, dict) else str(parsed_auth)
        except Exception as e:  # noqa: BLE001
            logger.warning("YouTube auth validation failed: %s", e)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="YouTube Music не принял данные входа — скопируйте заголовки запроса browse с music.youtube.com заново",
            )

    # 3. VK Music validation
    elif service == Service.VK:
        if not req.token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Token is required to connect VK Music",
            )
        user_agent = req.user_agent or settings.VK_DEFAULT_USER_AGENT
        saved_extra_data = json.dumps({"user_agent": user_agent})
        try:
            from vkpymusic import Service as VkService

            def _validate_vk():
                VkService(user_agent, req.token).get_songs_by_id(["1_1"])

            await run_in_threadpool(_validate_vk)
            account_name = "VK Музыка"
        except Exception as e:  # noqa: BLE001
            # Check if error is access/auth related
            from vkpymusic.vk_api import VkApiException
            if isinstance(e, VkApiException) and e.error_code in (5, 17):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Недействительный токен VK",
                )
            logger.warning("VK token validation encountered non-auth error: %s", e)
            account_name = "VK Музыка"

    acc = await _upsert_service_account(
        db,
        current_user.id or 0,
        Service(service),
        is_active=True,
        token=saved_token,
        refresh_token=req.refresh_token,
        extra_data=saved_extra_data,
        account_name=account_name,
        account_id=account_id,
    )

    code = SERVICE_CODE_MAP.get(service, service.upper()[:2])
    name = SERVICE_NAME_MAP.get(service, service.capitalize())

    return ServiceConnectionStatus(
        service=service,
        code=code,
        name=name,
        connected=True,
        is_active=acc.is_active,
        account_name=acc.account_name,
        account_id=acc.account_id,
    )


@router.delete("/{service}/disconnect", response_model=ServiceConnectionStatus)
async def disconnect_service(
    service: ServiceName,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ServiceConnectionStatus:
    """Disconnect and remove credentials for a linked music service."""
    stmt = select(UserServiceAccount).where(
        UserServiceAccount.user_id == current_user.id,
        UserServiceAccount.service == service,
    )
    res = await db.exec(stmt)
    acc = res.first()
    if acc:
        await db.delete(acc)
        await invalidate_wave_cache(db, current_user.id or 0)
        await db.commit()

    code = SERVICE_CODE_MAP.get(service, service.upper()[:2])
    name = SERVICE_NAME_MAP.get(service, service.capitalize())

    return ServiceConnectionStatus(
        service=service,
        code=code,
        name=name,
        connected=False,
        is_active=False,
        account_name=None,
        account_id=None,
    )


@router.put("/{service}/toggle", response_model=ServiceConnectionStatus)
async def toggle_service(
    service: ServiceName,
    req: ToggleServiceRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ServiceConnectionStatus:
    """Enable or disable a service source for search and recommendations."""
    acc = await _upsert_service_account(
        db,
        current_user.id or 0,
        Service(service),
        is_active=req.is_active,
        overwrite_token=False,
    )

    code = SERVICE_CODE_MAP.get(service, service.upper()[:2])
    name = SERVICE_NAME_MAP.get(service, service.capitalize())

    return ServiceConnectionStatus(
        service=service,
        code=code,
        name=name,
        connected=bool(acc.token or acc.extra_data),
        is_active=acc.is_active,
        account_name=acc.account_name,
        account_id=acc.account_id,
    )


@router.post("/youtube/oauth/device-code", response_model=YouTubeDeviceCodeResponse)
async def get_youtube_device_code(
    current_user: Annotated[User, Depends(get_current_active_user)],
    req: YouTubeDeviceCodeRequest | None = None,
) -> YouTubeDeviceCodeResponse:
    """Initiates Google OAuth TV/Device Code flow for YouTube Music authorization."""
    _ = current_user
    cid = (req.client_id if req else None) or settings.YOUTUBE_CLIENT_ID
    csec = (req.client_secret if req else None) or settings.YOUTUBE_CLIENT_SECRET
    if not cid or not csec:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google OAuth CLIENT_ID and CLIENT_SECRET must be configured in settings or provided in request body",
        )

    try:
        creds = OAuthCredentials(client_id=cid, client_secret=csec)
        code_data = await run_in_threadpool(creds.get_code)
        return YouTubeDeviceCodeResponse(
            device_code=code_data["device_code"],
            user_code=code_data["user_code"],
            verification_url=code_data["verification_url"],
            expires_in=code_data["expires_in"],
            interval=code_data["interval"],
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("Failed to obtain YouTube device code: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Ошибка получения кода авторизации YouTube: {e}",
        )


@router.post("/youtube/oauth/poll-token")
async def poll_youtube_token(
    req: YouTubePollTokenRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Polls Google for tokens after user enters code on verification_url and saves to user account."""
    cid = req.client_id or settings.YOUTUBE_CLIENT_ID
    csec = req.client_secret or settings.YOUTUBE_CLIENT_SECRET
    if not cid or not csec:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CLIENT_ID and CLIENT_SECRET are required",
        )

    creds = OAuthCredentials(client_id=cid, client_secret=csec)
    try:
        token_data = await run_in_threadpool(creds.token_from_code, req.device_code)
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "authorization_pending" in msg:
            return {"status": "pending", "message": "Ожидание подтверждения пользователем"}
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Ошибка авторизации: {e}",
        )

    if not isinstance(token_data, dict) or token_data.get("error") or not token_data.get("access_token"):
        error_code = token_data.get("error") if isinstance(token_data, dict) else None
        if error_code in ("authorization_pending", "slow_down"):
            return {"status": "pending", "message": "Ожидание подтверждения пользователем"}
        if error_code == "access_denied":
            detail = "Вход отклонён. Проверьте, что ваша почта добавлена в Test users приложения Google"
        elif error_code == "expired_token":
            detail = "Код входа истёк — начните привязку заново"
        else:
            detail = "Google не выдал доступ к YouTube Music — попробуйте привязать заново"
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)

    await _upsert_service_account(
        db,
        current_user.id or 0,
        Service.YOUTUBE,
        is_active=True,
        token=json.dumps(token_data),
        refresh_token=token_data.get("refresh_token"),
        account_name="YouTube Music",
    )
    return {"status": "connected", "service": "youtube", "account_name": "YouTube Music"}


@router.post("/yandex/oauth/device-code", response_model=YouTubeDeviceCodeResponse)
async def get_yandex_device_code(
    current_user: Annotated[User, Depends(get_current_active_user)],
) -> YouTubeDeviceCodeResponse:
    """Starts Yandex OAuth Device Flow: returns a code the user enters on the verification page."""
    from yandex_music import Client

    try:
        code = await run_in_threadpool(Client().request_device_code)
    except Exception as e:  # noqa: BLE001
        logger.warning("Failed to obtain Yandex device code: %s", e)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Не удалось получить код входа Яндекса: {e}",
        )

    return YouTubeDeviceCodeResponse(
        device_code=code.device_code,
        user_code=code.user_code,
        verification_url=code.verification_url,
        expires_in=code.expires_in,
        interval=code.interval,
    )


@router.post("/yandex/oauth/poll-token")
async def poll_yandex_token(
    req: YandexPollTokenRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Polls Yandex for the token after the user confirms the code, then saves it to the user account."""
    from yandex_music import Client
    from yandex_music.exceptions import DeviceAuthError

    try:
        token = await run_in_threadpool(Client().poll_device_token, req.device_code)
    except DeviceAuthError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Вход в Яндекс не завершён: {e}",
        )

    if token is None:
        return {"status": "pending", "message": "Ожидание подтверждения пользователем"}

    account_name = "Яндекс Музыка"
    account_id: str | None = None
    try:
        ym_client = await run_in_threadpool(Client(token.access_token).init)
        if ym_client.me and ym_client.me.account:
            account_name = ym_client.me.account.full_name or ym_client.me.account.login or account_name
            account_id = str(ym_client.me.account.uid) if ym_client.me.account.uid else None
    except Exception as e:  # noqa: BLE001
        logger.warning("Yandex account info failed: %s", e)

    await _upsert_service_account(
        db,
        current_user.id or 0,
        Service.YANDEX,
        is_active=True,
        token=token.access_token,
        refresh_token=token.refresh_token,
        account_name=account_name,
        account_id=account_id,
    )
    return {"status": "connected", "service": "yandex", "account_name": account_name}


def _vk_login_step(login: str, password: str, code: str | None) -> dict[str, Any]:
    """One step of VK login by login/password. Returns the token or what VK asks for next."""
    from vkpymusic import Service as VkService
    from vkpymusic import VkMobileClient
    from vkpymusic.vk_api import VkApiException
    from vkpymusic.vk_api.vk_api_extensions import make_request
    from vkpymusic.vk_api.vk_api_request_builder import VkApiRequestBuilder

    client = VkMobileClient
    request = VkApiRequestBuilder.build_req_auth(login=login, password=password, client=client, code=code)
    try:
        response = make_request(request)
    except VkApiException as e:
        details = e.details if isinstance(e.details, dict) else {}
        error = details.get("error")
        if error == "need_validation":
            sid = details.get("validation_sid")
            if sid and not code:
                try:
                    make_request(VkApiRequestBuilder.build_req_2fa_code(client=client, sid=sid))
                except VkApiException:
                    pass
            return {
                "status": "need_code",
                "validation_type": details.get("validation_type"),
                "phone_mask": details.get("phone_mask"),
            }
        if error == "invalid_request":
            return {"status": "need_code", "invalid_code": True}
        if error == "need_captcha":
            return {"status": "need_captcha"}
        if error == "invalid_client":
            return {"status": "error", "message": "Неверный логин или пароль"}
        if error == "9;Flood control" or details.get("error_type") == "password_bruteforce_attempt":
            return {"status": "error", "message": "Слишком много попыток входа. Попробуйте позже"}
        return {"status": "error", "message": details.get("error_description") or "VK отклонил вход"}

    token = response.data.get("access_token") if response and response.data else None
    if not token:
        return {"status": "error", "message": "VK не выдал токен"}

    account_name = "VK Музыка"
    try:
        info = VkService(client.user_agent, token).get_user_info()
        name = " ".join(part for part in (getattr(info, "first_name", None), getattr(info, "last_name", None)) if part)
        account_name = name or account_name
    except Exception as e:  # noqa: BLE001
        logger.warning("VK user info failed: %s", type(e).__name__)

    return {
        "status": "connected",
        "token": token,
        "user_agent": client.user_agent,
        "account_name": account_name,
        "account_id": str(response.data.get("user_id")) if response.data.get("user_id") else None,
    }


@router.post("/vk/login")
async def login_vk(
    req: VkLoginRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Links VK Music by login and password. The password is used once and never stored."""
    if not req.login.strip() or not req.password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Введите логин и пароль VK")

    try:
        result = await run_in_threadpool(
            _vk_login_step, req.login.strip(), req.password, (req.code or "").strip() or None
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("VK login failed: %s", type(e).__name__)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Не удалось связаться с VK")

    if result["status"] == "error":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["message"])
    if result["status"] != "connected":
        return result

    await _upsert_service_account(
        db,
        current_user.id or 0,
        Service.VK,
        is_active=True,
        token=result["token"],
        extra_data=json.dumps({"user_agent": result["user_agent"]}),
        account_name=result["account_name"],
        account_id=result["account_id"],
    )
    return {"status": "connected", "service": "vk", "account_name": result["account_name"]}


@router.get("/spotify/oauth/config", response_model=SpotifyOAuthConfigResponse)
async def get_spotify_oauth_config() -> SpotifyOAuthConfigResponse:
    """Returns whether a server-level Spotify Client ID is configured."""
    return SpotifyOAuthConfigResponse(
        has_server_client=bool(settings.SPOTIFY_CLIENT_ID),
        client_id=settings.SPOTIFY_CLIENT_ID,
    )


@router.post("/spotify/oauth/exchange")
async def exchange_spotify_oauth_code(
    req: SpotifyOAuthExchangeRequest,
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """Exchanges a Spotify PKCE authorization code for tokens and links the user's Premium account."""
    custom_cid = (req.client_id or "").strip()
    cid = custom_cid or settings.SPOTIFY_CLIENT_ID
    csec = (req.client_secret or "").strip() or (settings.SPOTIFY_CLIENT_SECRET if not custom_cid else None)
    if not cid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Укажите Spotify Client ID для авторизации",
        )

    token_data: dict[str, str] = {
        "grant_type": "authorization_code",
        "code": req.code,
        "redirect_uri": req.redirect_uri,
        "client_id": cid,
        "code_verifier": req.code_verifier,
    }
    if csec:
        token_data["client_secret"] = csec

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            token_resp = await client.post("https://accounts.spotify.com/api/token", data=token_data)
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Не удалось связаться со Spotify: {exc}",
            ) from exc

        if token_resp.status_code >= 400:
            err_payload = token_resp.json() if token_resp.content else {}
            err_msg = err_payload.get("error_description") or err_payload.get("error") or "Ошибка авторизации Spotify"
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err_msg)

        tokens = token_resp.json()
        access_token = tokens.get("access_token")
        refresh_token = tokens.get("refresh_token")
        if not access_token:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Spotify не выдал access_token")

        try:
            me_resp = await client.get(
                "https://api.spotify.com/v1/me",
                headers={"Authorization": f"Bearer {access_token}"},
            )
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Не удалось получить профиль Spotify: {exc}",
            ) from exc

        if me_resp.status_code >= 400:
            raw_body = me_resp.text
            logger.warning("Spotify /v1/me failed (%s): %s", me_resp.status_code, raw_body)
            spotify_msg = raw_body
            try:
                err_json = me_resp.json()
                if isinstance(err_json, dict):
                    err_obj = err_json.get("error")
                    if isinstance(err_obj, dict) and err_obj.get("message"):
                        spotify_msg = err_obj["message"]
                    elif isinstance(err_obj, str):
                        spotify_msg = err_json.get("error_description") or err_obj
            except ValueError:
                spotify_msg = raw_body
            if me_resp.status_code == 403 and "unavailable in this country" in spotify_msg.lower():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Spotify недоступен в этом регионе с текущего IP-адреса. Включите VPN и попробуйте снова.",
                )
            hint = (
                " Убедитесь, что аккаунт добавлен в User Management приложения."
                if me_resp.status_code == 403
                else ""
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Не удалось получить профиль Spotify ({me_resp.status_code}: {spotify_msg}).{hint}",
            )

        me = me_resp.json()

    # Spotify removed the `product` field from GET /v1/me for Development/Personal-tier apps.
    # Reject only when Spotify explicitly reports a non-premium tier.
    product = me.get("product")
    if product is not None and product != "premium":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Для воспроизведения Spotify через плеер требуется подписка Spotify Premium",
        )

    expires_at = time.time() + int(tokens.get("expires_in") or 3600)
    extra: dict[str, Any] = {
        "client_id": cid,
        "refresh_token": refresh_token,
        "expires_at": expires_at,
    }
    if csec:
        extra["client_secret"] = csec

    account_name = me.get("display_name") or me.get("id") or "Spotify"
    account_id = me.get("id")

    await _upsert_service_account(
        db,
        current_user.id or 0,
        Service.SPOTIFY,
        is_active=True,
        token=access_token,
        refresh_token=refresh_token,
        extra_data=json.dumps(extra),
        account_name=account_name,
        account_id=account_id,
    )
    return {"status": "connected", "service": "spotify", "account_name": account_name}


@router.get("/spotify/token", response_model=SpotifyTokenResponse)
async def get_spotify_access_token(
    current_user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SpotifyTokenResponse:
    """Returns a fresh Spotify access token for the frontend Web Playback SDK."""
    stmt = select(UserServiceAccount).where(
        UserServiceAccount.user_id == (current_user.id or 0),
        UserServiceAccount.service == Service.SPOTIFY,
    )
    acc = (await db.exec(stmt)).first()
    if not acc or not acc.is_active or not (acc.token or acc.extra_data):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Spotify не привязан")

    access_token = decrypt_secret(acc.token)
    extra_raw = decrypt_secret(acc.extra_data)
    extra: dict[str, Any] = {}
    if extra_raw:
        try:
            parsed = json.loads(extra_raw)
            if isinstance(parsed, dict):
                extra = parsed
        except json.JSONDecodeError:
            pass

    expires_at = extra.get("expires_at")
    refresh_token = extra.get("refresh_token") or decrypt_secret(acc.refresh_token)
    client_id = extra.get("client_id") or settings.SPOTIFY_CLIENT_ID
    client_secret = extra.get("client_secret")

    needs_refresh = not access_token or (isinstance(expires_at, (int, float)) and time.time() >= float(expires_at) - 60)
    if needs_refresh and refresh_token and client_id:
        data: dict[str, str] = {
            "grant_type": "refresh_token",
            "refresh_token": str(refresh_token),
            "client_id": str(client_id),
        }
        if client_secret:
            data["client_secret"] = str(client_secret)

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post("https://accounts.spotify.com/api/token", data=data)
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Сессия Spotify истекла — перепривяжите аккаунт",
            )
        payload = resp.json()
        access_token = payload.get("access_token")
        if not access_token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Spotify не вернул токен")
        if payload.get("refresh_token"):
            refresh_token = payload["refresh_token"]
            extra["refresh_token"] = refresh_token
        extra["expires_at"] = time.time() + int(payload.get("expires_in") or 3600)

        acc.token = encrypt_secret(access_token)
        acc.refresh_token = encrypt_secret(refresh_token)
        acc.extra_data = encrypt_secret(json.dumps(extra))
        db.add(acc)
        await db.commit()

    if not access_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Токен Spotify недоступен")

    return SpotifyTokenResponse(access_token=access_token)
