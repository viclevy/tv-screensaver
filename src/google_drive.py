# google_drive.py -- Google Drive API integration for screensaver media
import os
import logging
import requests
from datetime import datetime
from googleapiclient.discovery import build
from google.oauth2 import service_account

from config import SERVICE_ACCOUNT_FILE, FOLDER_NAME, TMP_DIR

logger = logging.getLogger(__name__)

SCOPES = ['https://www.googleapis.com/auth/drive.readonly']


def get_drive_service():
    """Build and return an authorized Google Drive API service object."""
    creds = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE,
        scopes=SCOPES
    )
    return build('drive', 'v3', credentials=creds, cache_discovery=False)


def get_folder_id(service, folder_name):
    """Find the folder ID by searching for the folder name."""
    query = f"name='{folder_name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
    try:
        results = service.files().list(
            q=query,
            fields="files(id, name)"
        ).execute()

        files = results.get('files', [])
        if not files:
            raise ValueError(f"Folder '{folder_name}' not found in Google Drive")

        return files[0]['id']
    except Exception as e:
        logger.error(f"Error finding folder '{folder_name}': {e}")
        raise


def get_folder_modified_time(service, folder_id):
    """Return the modifiedTime of the folder as an ISO string (cheap metadata-only call)."""
    result = service.files().get(fileId=folder_id, fields="modifiedTime").execute()
    return result.get("modifiedTime")


def list_media_files(service, folder_id):
    """
    List all media files (images and videos) in the specified folder.
    Returns list of file metadata dicts with id, name, mimeType, webContentLink.
    """
    # Query for image and video files (not folders)
    query = f"'{folder_id}' in parents and trashed=false and (mimeType contains 'image/' or mimeType contains 'video/')"
    all_files = []
    page_token = None
    
    try:
        while True:
            results = service.files().list(
                q=query,
                fields="nextPageToken, files(id, name, mimeType, webContentLink, createdTime, imageMediaMetadata)",
                pageSize=100,
                pageToken=page_token
            ).execute()

            files = results.get('files', [])
            for f in files:
                # Prefer EXIF capture time; fall back to Drive createdTime
                img_meta = f.get("imageMediaMetadata") or {}
                exif_time = img_meta.get("time")  # format: "YYYY:MM:DD HH:MM:SS"
                if exif_time:
                    try:
                        taken_time = datetime.strptime(exif_time, "%Y:%m:%d %H:%M:%S").isoformat()
                    except ValueError:
                        taken_time = f.get("createdTime")
                else:
                    taken_time = f.get("createdTime")

                file_info = {
                    "id": f.get("id"),
                    "name": f.get("name"),
                    "mimeType": f.get("mimeType"),
                    "webContentLink": f.get("webContentLink"),
                    "takenTime": taken_time,
                }
                all_files.append(file_info)
            
            page_token = results.get('nextPageToken')
            if not page_token:
                break
        
        logger.info(f"Found {len(all_files)} media files in folder '{FOLDER_NAME}'")
        return all_files
    except Exception as e:
        logger.error(f"Error listing media files: {e}")
        raise


def download_media_item(item, dest_dir=TMP_DIR, service=None):
    """
    Downloads a single media item from Google Drive and saves it locally.
    Returns local file path.
    """
    os.makedirs(dest_dir, exist_ok=True)
    
    try:
        if service is None:
            service = get_drive_service()
        
        filename = item.get("name") or f"{item['id']}.bin"
        local = os.path.join(dest_dir, filename)
        
        # Use the Drive API's get_media() for proper authenticated downloads
        file_id = item["id"]
        request = service.files().get_media(fileId=file_id)
        
        with open(local, "wb") as f:
            # Use HttpRequest's execute() with stream support
            media_file = request.execute()
            f.write(media_file)
            f.flush()
            f.close()
        
        logger.info(f"Downloaded: {filename}")
        return local
    except Exception as e:
        logger.error(f"Error downloading media item {item.get('name')}: {e}")
        raise


def check_connectivity(service, folder_name):
    """Verify Drive is reachable and the media folder has content.

    Returns (folder_id, media_files) on success.
    Raises on any connectivity or content issue.
    """
    folder_id = get_folder_id(service, folder_name)
    media_files = list_media_files(service, folder_id)
    if not media_files:
        raise ValueError(f"No media files found in folder '{folder_name}'")
    return folder_id, media_files


def build_service():
    """Backward compatibility: alias for get_drive_service()."""
    return get_drive_service()
