from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch
from media_server import HTTP, Media, ThreadingHTTPServer
from playlists import Playlists, video_id


class PlaylistTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.music = self.home / 'Music'
        (self.music / 'Album').mkdir(parents=True)
        for name in ('a.mp3', 'Album/1.flac', 'Album/2.ogg', 'notes.txt'):
            (self.music / name).write_bytes(b'x')
        (self.home / 'secret.mp3').write_bytes(b'x')
        for patcher in (patch('media_server.STATE', self.home / 'state.json'), patch.object(Media, 'notify')):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.media = Media()
        self.media.playlists = Playlists(self.home / 'lists.json', self.music)

    def do(self, do, **args):
        return self.media.control({'action': 'playlist', 'do': do, **args})

    def ended(self, failed=False):
        with self.media.lock:
            self.media.finished(failed)

    def test_every_kind_of_link(self):
        for link in ('0t_I5IdYGBg', 'https://www.youtube.com/watch?v=0t_I5IdYGBg&list=PL1&t=3', 'youtu.be/0t_I5IdYGBg?si=x',
                     'https://music.youtube.com/watch?v=0t_I5IdYGBg', 'https://youtube.com/shorts/0t_I5IdYGBg'):
            self.assertEqual(video_id(link), '0t_I5IdYGBg', link)
        for other in ('https://evil.example/watch?v=0t_I5IdYGBg', 'https://youtube.com/', 'a.mp3'):
            self.assertIsNone(video_id(other), other)

    def test_mixed_list_goes_on_by_itself_and_rests_at_the_end(self):
        self.assertEqual(self.do('add', items=['youtu.be/0t_I5IdYGBg', 'a.mp3', 'Album'])['added'], ['0t_I5IdYGBg', 'a', '1', '2'])
        self.do('play')
        self.media.control({'action': 'volume', 'volume': 30})
        seen = []
        while self.media.state['mode'] == 'video':
            self.assertEqual(self.media.state['volume'], 30)
            seen.append(self.media.state.get('song') or self.media.state['video_id'])
            self.ended()
        self.assertEqual(seen, ['0t_I5IdYGBg', 'a.mp3', 'Album/1.flac', 'Album/2.ogg'])

    def test_a_list_where_nothing_plays_ends(self):
        self.do('add', items=['a.mp3', 'Album'])
        self.do('play')
        for _ in range(5):
            self.ended(failed=True)
        self.assertEqual(self.media.state['mode'], 'idle')

    def test_changes_while_playing(self):
        self.do('add', items=['a.mp3', 'Album'])
        self.do('play', number=1)
        self.do('move', number=3, to=2)
        self.do('remove', number=1)          # the one that plays now
        self.assertEqual(self.do('next')['entries'][0], {'number': 1, 'title': '2', 'from': 'Album/2.ogg', 'playing': True})
        self.assertFalse(self.do('previous')['ok'])

    def test_a_direct_video_or_stop_leaves_the_list(self):
        self.do('add', items=['a.mp3', 'Album'])
        self.do('play')
        self.media.control({'action': 'play', 'video_id': '0t_I5IdYGBg'})
        self.ended()
        self.assertEqual(self.media.state['video_id'], '0t_I5IdYGBg')
        self.assertFalse(self.do('next')['ok'])

    def test_wrong_entries_change_nothing_and_say_why(self):
        for wrong in ('../secret.mp3', '/etc/passwd', 'missing.mp3', 'notes.txt'):
            answer = self.do('add', items=['a.mp3', wrong])
            self.assertIn(wrong, answer['error'])
        self.assertEqual(self.do('show')['entries'], [])
        self.assertIn('empty', self.do('play')['error'])

    def test_links_out_of_the_music_folder_are_refused_when_added_and_when_opened(self):
        (self.music / 'Album/link.mp3').symlink_to(self.home / 'secret.mp3')
        self.assertIn('link.mp3', self.do('add', items=['Album'])['error'])
        self.assertEqual(self.do('show')['entries'], [])
        (self.music / 'Album/link.mp3').unlink()
        self.do('add', items=['Album'])
        (self.music / 'Album').rename(self.home / 'Elsewhere')
        (self.music / 'Album').symlink_to(self.home / 'Elsewhere')          # the parent became a link after the entry was added
        with self.assertRaises(ValueError):
            self.media.playlists.open_song('Album/1.flac')
        for name in ('../secret.mp3', 'notes.txt', 'Folder.mp3'):
            (self.music / 'Folder.mp3').mkdir(exist_ok=True)
            with self.assertRaises((ValueError, OSError), msg=name):
                self.media.playlists.open_song(name)

    def test_the_song_is_served_only_for_its_own_turn(self):
        (self.music / 'a.mp3').write_bytes(b'0123456789')
        http = ThreadingHTTPServer(('127.0.0.1', 0), HTTP)
        http.media = self.media
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)

        def get(turn, **headers):
            try:
                with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{http.server_port}/song?{turn}', headers=headers)) as answer:
                    return answer.status, answer.read()
            except urllib.error.HTTPError as error:
                return error.code, None
        self.do('add', items=['a.mp3', 'Album'])
        turn = self.do('play')['generation']
        self.assertEqual(get(turn), (200, b'0123456789'))
        self.assertEqual(get(turn, Range='bytes=4-6'), (206, b'456'))
        self.assertEqual(get(turn, Range='bytes=99-')[0], 416)
        self.do('next')
        self.assertEqual(get(turn)[0], 404)
        self.media.control({'action': 'stop'})
        self.assertEqual(get(turn + 2)[0], 404)

    def test_the_place_is_kept_through_every_change(self):
        """Aria's case: play B of A B C, take out A, then B; C must still come. And the rest of its family."""
        for steps, then in (([('remove', 1, None), ('remove', 1, None)], 'C'), ([('remove', 2, None), ('remove', 1, None)], 'C'),
                            ([('remove', 2, None), ('move', 2, 1)], None), ([('move', 1, 3), ('remove', 1, None)], 'C'),
                            ([('move', 2, 1), ('remove', 1, None)], 'A'), ([('remove', 3, None), ('remove', 2, None)], None)):
            for name in 'ABC':
                (self.music / f'{name}.mp3').write_bytes(b'x')
            self.media.playlists.lists = {}
            self.do('add', items=['A.mp3', 'B.mp3', 'C.mp3'])
            self.do('play', number=2)
            for do, number, to in steps:
                self.assertTrue(self.do(do, number=number, to=to)['ok'])
            self.ended()
            self.assertEqual(self.media.state.get('title'), then, steps)

    def test_lists_are_kept(self):
        self.do('add', list='Вечер', items=['a.mp3'])
        self.assertEqual(Playlists(self.home / 'lists.json', self.music).show('Вечер')[0]['title'], 'a')


if __name__ == '__main__':
    unittest.main()
