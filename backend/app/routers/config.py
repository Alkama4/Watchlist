import os

from fastapi import APIRouter
from app.schemas import ConfigJellyfinOut, ConfigVideoAssetsOut
from app.integrations.jellyfin import (
    jellyfin_get,
    JELLYFIN_API_KEY,
    JELLYFIN_URL,
    JELLYFIN_SERVER_ID,
)

router = APIRouter()


@router.get("/jellyfin", response_model=ConfigJellyfinOut, response_model_exclude_none=True)
async def jellyfin_configruation_and_status(connection_check: bool | None = None):
    payload: dict = {
        "base_url": JELLYFIN_URL or False,
        "server_id": JELLYFIN_SERVER_ID or False,
        "api_key_exists": bool(JELLYFIN_API_KEY and JELLYFIN_API_KEY.strip()),
        "is_configured": bool(JELLYFIN_API_KEY and JELLYFIN_API_KEY.strip() and JELLYFIN_URL)
    }

    if connection_check:
        try:
            await jellyfin_get("/health")
            payload["server_reachable"] = True
        except Exception:
            payload["server_reachable"] = False

        if payload["server_reachable"]:
            try:
                system_info = await jellyfin_get("/System/Info")
                payload["auth_success"] = system_info is not None
            except Exception:
                payload["auth_success"] = False
        else:
            payload["auth_success"] = False

    return payload

@router.get("/video_assets", response_model=ConfigVideoAssetsOut)
async def video_assets_configruation_and_status():
    video_asset_config = os.environ.get("VIDEO_ASSET_CONFIG", None)

    return {
        "is_configured": bool(video_asset_config)
    }
