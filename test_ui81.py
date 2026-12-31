"""Regression tests for the offline evidence viewer and the 0.8.1 presentation layer."""
import base64
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import unittest

from ui import build
from lab import service08

ROOT = Path(__file__).resolve().parent


class Markup(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.ids = []
        self.links = []
        self.scripts = []
        self.images = []
        self.csp = ""
        self.fragments = []
        self.embedded = False
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'id' in a:
            self.ids.append(a['id'])
        if 'href' in a:
            self.links.append(a['href'])
        if tag == 'script':
            self.embedded = a.get('id') == 'bundle'
            self.scripts.append(a.get('src'))
        if tag == 'img':
            self.images.append(a['src'])
        if tag == 'meta' and a.get('http-equiv') == 'Content-Security-Policy':
            self.csp = a['content']

    def handle_endtag(self, tag):
        if tag == 'script':
            self.embedded = False

    def handle_data(self, data):
        if self.embedded:
            self.fragments.append(data)


class TestInterface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.offline = Markup((ROOT / 'DeepSeek-演示.html').read_text('utf8'))
        cls.data = json.loads(''.join(cls.offline.fragments))

    def test_generated_assets_match_source(self):
        for kind in ['archive', 'studio']:
            for path, data in build.assemble(kind).items():
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                expected = hashlib.sha256((data+'\n').encode('utf8')).hexdigest()
                self.assertEqual(actual, expected, str(path))

    def test_no_external_resources_and_no_live_mode_offline(self):
        page = self.offline
        self.assertIn("connect-src 'none'", page.csp)
        self.assertIn("form-action 'none'", page.csp)
        self.assertTrue(all(link.startswith('#') for link in page.links))
        self.assertEqual(page.scripts, [None, None])
        self.assertNotIn('mode', page.ids)
        self.assertEqual(len(page.images), 1)
        media, data = page.images[0].split(',', 1)
        self.assertEqual(media, 'data:image/jpeg;base64')
        shot = ROOT / 'deepseek/browser_live/live.jpg'
        self.assertEqual(hashlib.sha256(base64.b64decode(data, validate=True)).digest(),
                         hashlib.sha256(shot.read_bytes()).digest())

    def test_ids_unique_and_internal_references_resolve(self):
        for page in [self.offline] + [
            Markup((ROOT / folder / 'index.html').read_text('utf8'))
            for folder in ['web08', 'web']
        ]:
            self.assertEqual(len(page.ids), len(set(page.ids)))
            for link in page.links:
                if link.startswith('#'):
                    self.assertIn(link[1:], page.ids)

    def test_answers_are_preserved_not_simulated(self):
        rows = self.data['records']
        self.assertEqual(len(rows), 226)
        self.assertEqual(len({r['id'] for r in rows}), len(rows))
        self.assertEqual({r['model'] for r in rows}, {'deepseek-flash'})
        self.assertEqual([{k:v for k,v in r.items() if k!='status'} for r in rows],
                         service08.rows_view())
        self.assertEqual(sum(r['input'] + r['output'] for r in rows), 29612)
        self.assertEqual(self.data['overview'], service08.overview())

    def test_public_failure_and_approval_evidence(self):
        sample = self.data['example']
        self.assertEqual(sample['before']['passed'], 3)
        self.assertEqual(sample['answer']['text'], 'col.upper()')
        self.assertIn('+    col = reversed(col.upper())', sample['patch'])
        after = sample['result']
        self.assertEqual((after['public']['passed'], after['holdout']['passed']), (5, 5))
        self.assertEqual((after['grid']['failed'], after['grid']['n']), (0, 36556))

    def test_pair_identities_and_retention(self):
        pairs = self.data['pairs']
        self.assertEqual(len({p['id'] for p in pairs}), 8)
        rows = {r['id']:r for r in self.data['records']}
        self.assertEqual(len({p[k] for p in pairs for k in ('blind','feedback')}), 16)
        for k, count in [('blind', 4), ('feedback', 8)]:
            for p in pairs:
                self.assertEqual(p[k], '08-'+k+'-'+p['id'])
            self.assertEqual(sum(rows[p[k]]['status'] in ('passed','unchanged')
                                 for p in pairs), count)
        self.assertEqual(sum(rows[p['feedback']]['status']=='unchanged' for p in pairs), 1)

    def test_six_previews_show_public_failures_only(self):
        items = build.previews()
        self.assertEqual(len(items), 6)
        for item in items.values():
            self.assertFalse(item['fail']['ok'])
            self.assertEqual(sum(r[2]=='issue' for r in item['rows']), 1)
            self.assertNotIn('holdout', item)
            self.assertNotIn('answer', item)
        self.assertEqual(items['index']['fail']['input'], ['b'])

    def test_data_does_not_close_the_script_element(self):
        raw = '</script><b>&\u2028\u2029'
        encoded = build.js({'answer': raw})
        self.assertNotIn('<', encoded)
        self.assertNotIn('&', encoded)
        self.assertEqual(json.loads(encoded)['answer'], raw)


if __name__ == '__main__':
    unittest.main()
