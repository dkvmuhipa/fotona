import re
import httpx

from app.config import GOOGLE_DRIVE_API_KEY

SUPPORTED_EXTENSIONS = {
    "JPG", "JPEG", "PNG", "WEBP", "HEIC",
    "CR2", "CR3", "NEF", "ARW", "DNG", "RAF", "ORF", "RW2",
    "MP4", "MOV",
}

DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"


def extract_drive_folder_id(url_or_id: str) -> str | None:
    """Ekstrak Google Drive Folder ID dari berbagai format URL atau ID mentah."""
    if not url_or_id:
        return None
    text = url_or_id.strip()
    patterns = [
        r"/folders/([a-zA-Z0-9_-]{10,})",
        r"[?&]id=([a-zA-Z0-9_-]{10,})",
        r"^([a-zA-Z0-9_-]{15,})$",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


async def list_drive_folder_recursive(
    folder_id: str,
    api_key: str | None = None,
    max_depth: int = 3,
) -> list[dict]:
    """
    Indeks file foto & RAW dari folder Google Drive publik ('Siapa saja yang memiliki link')
    secara rekursif termasuk subfolder.
    """
    key = (api_key or GOOGLE_DRIVE_API_KEY).strip()
    if not key:
        raise ValueError(
            "GOOGLE_DRIVE_API_KEY belum diisi di file .env. "
            "Gunakan Mode Demo Instan untuk mencoba langsung, atau isi API Key Google Drive v3 di .env."
        )

    collected: list[dict] = []

    async with httpx.AsyncClient(timeout=20.0) as client:
        async def _walk(current_folder_id: str, subfolder_name: str, depth: int):
            if depth > max_depth:
                return
            page_token = None
            while True:
                params = {
                    "q": f"'{current_folder_id}' in parents and trashed = false",
                    "fields": "nextPageToken, files(id, name, mimeType, size, thumbnailLink, webViewLink)",
                    "pageSize": 200,
                    "key": key,
                    "supportsAllDrives": "true",
                    "includeItemsFromAllDrives": "true",
                }
                if page_token:
                    params["pageToken"] = page_token

                resp = await client.get("https://www.googleapis.com/drive/v3/files", params=params)
                if resp.status_code != 200:
                    detail = resp.text[:200]
                    raise RuntimeError(
                        f"Gagal membaca Google Drive (HTTP {resp.status_code}). "
                        f"Pastikan folder publik ('Siapa saja yang memiliki link') & API Key aktif. Detail: {detail}"
                    )

                data = resp.json()
                for item in data.get("files", []):
                    mime = item.get("mimeType", "")
                    name = item.get("name", "")
                    if mime == DRIVE_FOLDER_MIME:
                        next_sub = name if subfolder_name == "Utama" else f"{subfolder_name}/{name}"
                        await _walk(item["id"], next_sub, depth + 1)
                    else:
                        ext = name.rsplit(".", 1)[-1].upper() if "." in name else ""
                        if ext in SUPPORTED_EXTENSIONS or mime.startswith("image/"):
                            thumb = item.get("thumbnailLink") or f"https://drive.google.com/thumbnail?id={item['id']}&sz=w1200"
                            # Upgrade default Google Drive thumbnail size from =s220 to =s1200
                            thumb = re.sub(r"=s\d+$", "=s1200", thumb)
                            collected.append(
                                {
                                    "filename": name,
                                    "subfolder": subfolder_name,
                                    "file_ext": ext or "IMG",
                                    "file_size_bytes": int(item.get("size") or 0),
                                    "drive_file_id": item["id"],
                                    "drive_web_link": item.get("webViewLink")
                                    or f"https://drive.google.com/file/d/{item['id']}/view",
                                    "thumbnail_url": thumb,
                                }
                            )

                page_token = data.get("nextPageToken")
                if not page_token:
                    break

        await _walk(folder_id, "Utama", 0)

    return collected


def fetch_drive_thumbnail_sync(drive_file_id: str, thumbnail_url: str | None = None) -> bytes:
    """Ambil thumbnail publik dari Google Drive untuk dibakar watermark di server."""
    urls = []
    if thumbnail_url:
        urls.append(thumbnail_url)
    urls.append(f"https://drive.google.com/thumbnail?id={drive_file_id}&sz=w1200")
    urls.append(f"https://lh3.googleusercontent.com/d/{drive_file_id}=w1200")

    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        for url in urls:
            try:
                r = client.get(url)
                if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
                    return r.content
            except Exception:
                continue

    raise RuntimeError(f"Thumbnail Google Drive untuk file {drive_file_id} tidak dapat dimuat.")
