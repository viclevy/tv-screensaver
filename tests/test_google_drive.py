import unittest
from unittest.mock import Mock, patch
import tempfile
import os

import google_drive


class TestGoogleDrive(unittest.TestCase):
    def test_get_folder_id_success(self):
        # mock service.files().list().execute() -> returns one folder
        first = {'files': [{'id': 'folder123', 'name': 'Screensaver'}]}

        mock_list = Mock()
        mock_list.execute.return_value = first

        mock_files = Mock()
        mock_files.list.return_value = mock_list

        mock_service = Mock()
        mock_service.files.return_value = mock_files

        fid = google_drive.get_folder_id(mock_service, 'Screensaver')
        self.assertEqual(fid, 'folder123')

    def test_get_folder_id_not_found_raises(self):
        mock_list = Mock()
        mock_list.execute.return_value = {'files': []}

        mock_files = Mock()
        mock_files.list.return_value = mock_list

        mock_service = Mock()
        mock_service.files.return_value = mock_files

        with self.assertRaises(ValueError):
            google_drive.get_folder_id(mock_service, 'Screensaver')

    def test_list_media_files_pagination(self):
        # first page has two files and a nextPageToken, second page has one
        first_res = {
            'files': [
                {'id': '1', 'name': 'a.jpg', 'mimeType': 'image/jpeg', 'webContentLink': 'u1'},
                {'id': '2', 'name': 'b.mp4', 'mimeType': 'video/mp4', 'webContentLink': 'u2'},
            ],
            'nextPageToken': 'token'
        }
        second_res = {
            'files': [
                {'id': '3', 'name': 'c.png', 'mimeType': 'image/png', 'webContentLink': 'u3'}
            ]
        }

        mock_list_ret = Mock()
        mock_list_ret.execute.side_effect = [first_res, second_res]

        mock_files = Mock()
        mock_files.list.return_value = mock_list_ret

        mock_service = Mock()
        mock_service.files.return_value = mock_files

        items = google_drive.list_media_files(mock_service, 'folder123')
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]['id'], '1')
        self.assertEqual(items[2]['webContentLink'], 'u3')

    def test_download_media_item_writes_file(self):
        # Mock the Drive API's get_media().execute() path
        mock_get_media = Mock()
        mock_get_media.execute.return_value = b'hello world'

        mock_files = Mock()
        mock_files.get_media.return_value = mock_get_media

        mock_service = Mock()
        mock_service.files.return_value = mock_files

        item = {'name': 'test.txt', 'id': 'id1'}

        with tempfile.TemporaryDirectory() as td:
            local = google_drive.download_media_item(item, dest_dir=td, service=mock_service)
            self.assertTrue(os.path.exists(local))
            with open(local, 'rb') as f:
                data = f.read()
            self.assertEqual(data, b'hello world')

    def test_build_service_alias(self):
        sentinel = object()
        with patch.object(google_drive, 'get_drive_service', return_value=sentinel):
            self.assertIs(google_drive.build_service(), sentinel)


if __name__ == '__main__':
    unittest.main()
