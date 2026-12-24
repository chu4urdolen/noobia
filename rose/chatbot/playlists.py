"""Rose's playlists: YouTube videos and songs from ~/Music in one order. Only the stored lists; media_server.py plays them."""
import json
import os
from pathlib import Path
import re
import secrets
import stat
from urllib.parse import parse_qs, urlparse

SONGS = {'.mp3', '.flac', '.ogg', '.oga', '.opus', '.m4a', '.aac', '.wav', '.webm'}
VIDEO = re.compile(r'[A-Za-z0-9_-]{11}')


def video_id(text):
    """The video in a YouTube link or a bare 11-character ID, or None."""
    if VIDEO.fullmatch(text):
        return text
    url = urlparse(text if '://' in text else 'https://' + text)
    host = (url.hostname or '').lower().removeprefix('www.').removeprefix('m.').removeprefix('music.')
    found = ''
    if host == 'youtu.be':
        found = url.path[1:].split('/')[0]
    elif host in {'youtube.com', 'youtube-nocookie.com'}:
        parts = url.path.strip('/').split('/')
        found = parse_qs(url.query).get('v', [''])[0] if parts[0] == 'watch' else parts[1] if len(parts) > 1 and parts[0] in {'shorts', 'embed', 'live'} else ''
    return found if VIDEO.fullmatch(found) else None


class Playlists:
    def __init__(self, path, music=None):
        self.path, self.music = Path(path), Path(music or Path.home() / 'Music').resolve()
        try:
            self.lists = json.loads(self.path.read_text())
        except FileNotFoundError:
            self.lists = {}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.lists, ensure_ascii=False, indent=1))
        os.replace(temporary, self.path)

    def song(self, text):
        """A file inside ~/Music (also through a link), given in full or relative to it."""
        path = (self.music / Path(text).expanduser()).resolve()
        if not path.is_relative_to(self.music):
            raise ValueError(f'{text}: songs must be inside {self.music}')
        if not path.exists():
            raise ValueError(f'{text}: not a YouTube link, and no such file in {self.music}')
        return path

    def open_song(self, name):
        """The song, opened; checked on the open file itself, because links and lists can change after an entry was added."""
        fd = os.open(self.music / name, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        real = Path(os.readlink(f'/proc/self/fd/{fd}'))
        if not (stat.S_ISREG(os.fstat(fd).st_mode) and real.is_relative_to(self.music) and real.suffix.lower() in SONGS):
            os.close(fd)
            raise ValueError(f'{name}: not a song file inside {self.music}')
        return os.fdopen(fd, 'rb')

    def entries(self, text, title=None):
        video = video_id(text)
        if video:
            return [{'id': secrets.token_urlsafe(8), 'video': video, 'title': title or video}]
        path = self.song(text)
        files = sorted(p for p in path.rglob('*') if p.suffix.lower() in SONGS) if path.is_dir() else [path]
        for file in files:
            self.open_song(file.relative_to(self.music)).close()        # every one of them, also behind links
        if not files:
            raise ValueError(f'{text}: no song I can play there')
        return [{'id': secrets.token_urlsafe(8), 'file': str(f.relative_to(self.music)), 'title': title or f.stem} for f in files]

    def add(self, name, texts, titles=None):
        """All or nothing: one wrong link changes no list."""
        new = [entry for text in texts for entry in self.entries(text.strip(), (titles or {}).get(text))]
        self.lists.setdefault(name, []).extend(new)
        self.save()
        return new

    def at(self, name, number):
        items = self.lists.get(name, [])
        if type(number) is not int or not 1 <= number <= len(items):
            raise ValueError(f'{name} has {len(items)} entries; give a number from 1 to {len(items)}' if items else f'{name} is empty')
        return items[number - 1]

    def remove(self, name, number):
        gone = self.at(name, number)
        self.lists[name].remove(gone)
        self.save()
        return gone

    def move(self, name, number, to):
        entry = self.at(name, number)
        self.at(name, to)
        self.lists[name].remove(entry)
        self.lists[name].insert(to - 1, entry)
        self.save()

    def delete(self, name):
        if self.lists.pop(name, None) is None:
            raise ValueError(f'There is no list called {name}')
        self.save()

    def find(self, name, item):
        return next((i for i, entry in enumerate(self.lists.get(name, [])) if entry['id'] == item), None)

    def show(self, name, playing=None):
        return [{'number': i + 1, 'title': e['title'], 'from': 'YouTube ' + e['video'] if 'video' in e else e['file'],
                 **({'playing': True} if e['id'] == playing else {})} for i, e in enumerate(self.lists.get(name, []))]
