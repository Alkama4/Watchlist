import httpx
import os

JELLYFIN_API_KEY = os.getenv("JELLYFIN_API_KEY")
JELLYFIN_URL = os.getenv("JELLYFIN_URL")
JELLYFIN_SERVER_ID = os.getenv("JELLYFIN_SERVER_ID")


async def jellyfin_get(path: str, params: dict | None = None) -> dict | str | None:
    if not JELLYFIN_URL or not JELLYFIN_API_KEY:
        return None

    url = f"{JELLYFIN_URL.rstrip('/')}{path}"
    headers = {
        "Authorization": f'MediaBrowser Token="{JELLYFIN_API_KEY}"',
        "Accept": "application/json",
    }

    async with httpx.AsyncClient() as client:
        resp = await client.get(url, headers=headers, params=params)

    if resp.status_code != 200:
        raise RuntimeError(f"Jellyfin returned {resp.status_code}: {resp.text}")

    if path == "/health":
        return resp.text.strip()

    return resp.json()


async def fetch_jellyfin_titles() -> dict:
    return await jellyfin_get(
        f"/Items",
        params={
            "IncludeItemTypes": "Movie,Series",
            "Recursive": "true",
            "Fields": "ProviderIds",
        },
    )

def build_jellyfin_map(jellyfin_response: dict) -> dict[str, str]:
    items = jellyfin_response.get("Items", [])
    return {
        item.get("ProviderIds", {}).get("Imdb"): item.get("Id")
        for item in items
        if item.get("ProviderIds", {}).get("Imdb")
    }

def resolve_jellyfin_id(jellyfin_map: dict, imdb_id: str) -> str | None:
    return jellyfin_map.get(imdb_id)
