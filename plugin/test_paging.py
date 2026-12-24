import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import batches as b


class PagingTests(unittest.TestCase):
    def test_large_library_with_server_cap(self):
        starts = []

        def page(path):
            q = parse_qs(urlsplit(path).query)
            self.assertEqual(q["Fields"], ["Path,ProviderIds"])
            self.assertEqual(q["Limit"], ["2000"])
            start = int(q["StartIndex"][0])
            starts.append(start)
            return dict(TotalRecordCount=10392, Items=[{"Id": str(n)}
                        for n in range(start, min(start+800, 10392))])

        with patch.object(b, "api", page):
            records = b.items("/Items?Fields=Path,ProviderIds&Limit=10000")
        self.assertEqual(starts, list(range(0,10392,800)))
        self.assertEqual(records[-1]["Id"], "10391")

    def test_empty(self):
        with patch.object(b, "api", return_value=dict(Items=[], TotalRecordCount=0)):
            self.assertEqual(b.items("/Items"), [])

    def test_incomplete_or_repeated(self):
        first = dict(Items=[dict(Id="a")], TotalRecordCount=2)
        for last in [first, dict(Items=[], TotalRecordCount=2),
                     dict(Items=[dict(Id="b")], TotalRecordCount=3)]:
            with patch.object(b, "api", side_effect=[first, last]), self.assertRaises(RuntimeError):
                b.items("/Items")

    def test_playlist_entries_can_share_media(self):
        items = [dict(Id="movie", PlaylistItemId=str(n)) for n in range(2)]
        with patch.object(b, "api", return_value=dict(Items=items, TotalRecordCount=2)):
            self.assertEqual(b.items("/Items"), items)
