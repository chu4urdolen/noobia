from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from media_server import Media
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

    def test_lists_are_kept(self):
        self.do('add', list='Вечер', items=['a.mp3'])
        self.assertEqual(Playlists(self.home / 'lists.json', self.music).show('Вечер')[0]['title'], 'a')


if __name__ == '__main__':
    unittest.main()
