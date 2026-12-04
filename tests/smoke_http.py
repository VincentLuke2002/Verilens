"""Local HTTP smoke checks; creates only temporary sessions, never saved reports."""
import http.cookiejar
import re
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


BASE = 'http://localhost:8081'


class HttpSmokeTests(unittest.TestCase):
    def setUp(self):
        self.client = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, path, data=None, headers=None):
        response = self.client.open(urllib.request.Request(BASE + path, data=data, headers=headers or {}), timeout=60)
        text = response.read().decode('utf-8')
        self.assertNotIn('Fatal error', text)
        return response, text

    def token(self):
        _, text = self.request('/app/new.php')
        return re.search(r'name="csrf_token" value="([^"]+)"', text).group(1)

    def test_read_only_pages(self):
        for path, heading in [('/', 'VeriLens'), ('/app/', 'Dashboard'),
                              ('/app/history.php', 'My Reports'), ('/app/model-lab.php', 'Annotation coverage')]:
            with self.subTest(path=path):
                _, text = self.request(path)
                self.assertIn(heading, text)

    def test_model_lab_rejects_invalid_csrf(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/app/model-lab.php', b'action=export_files&csrf_token=invalid')
        self.assertEqual(error.exception.code, 403)

    def test_saved_report_renders_progressive_disclosure(self):
        _, history = self.request('/app/history.php')
        report = re.search(r'/app/report\.php\?id=\d+', history)
        if not report:
            self.skipTest('No saved report exists to inspect')
        _, text = self.request(report.group(0))
        self.assertIn('REPORT OVERVIEW', text.upper())
        self.assertIn('<details', text)

    def test_async_evidence_rejects_invalid_csrf_as_json(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/app/evidence.php', b'submission_id=1&csrf_token=invalid', {'X-VeriLens-Async': '1'})
        self.assertEqual(error.exception.code, 403)
        self.assertIn('application/json', error.exception.headers['Content-Type'])

    def test_pasted_text_reaches_review_without_saving(self):
        body = urllib.parse.urlencode({'csrf_token': self.token(), 'input_type': 'text',
            'text': 'The council approved the measure after a recorded public vote.', 'next_action': 'review'}).encode()
        response, text = self.request('/app/new.php', body)
        self.assertIn('/app/review.php', response.url)
        self.assertIn('Review the scan', text)

    def test_txt_upload_is_inferred_even_when_paste_mode_is_selected(self):
        boundary = 'VeriLensSmokeBoundary'
        fixture = Path(__file__).parent / 'fixtures' / 'sample-article.txt'
        fields = {'csrf_token': self.token(), 'input_type': 'text', 'next_action': 'review'}
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                 for name, value in fields.items()]
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="content_file"; filename="sample.txt"\r\nContent-Type: text/plain\r\n\r\n'.encode()
                     + fixture.read_bytes() + f'\r\n--{boundary}--\r\n'.encode())
        response, text = self.request('/app/new.php', b''.join(parts),
            {'Content-Type': 'multipart/form-data; boundary=' + boundary})
        self.assertIn('/app/review.php', response.url)
        self.assertIn('Review the scan', text)


if __name__ == '__main__':
    unittest.main()
