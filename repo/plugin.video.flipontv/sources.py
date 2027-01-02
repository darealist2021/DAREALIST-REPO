"""The free services: where their channel lists are, and how to read them."""
import gzip
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
WHERE = 'https://raw.githubusercontent.com/darealist2021/DAREALIST-REPO/main/launcher/flipon-sources.json'
GITHUB = 'https://raw.githubusercontent.com/'
LISTS = GITHUB + 'iptv-org/iptv/master/streams/us_%s.m3u'
FAST = GITHUB + 'BuddyChewChew/fast-channels/main/'
XUMO = GITHUB + 'BuddyChewChew/xumo-playlist-generator/main/playlists/'
TUBI = GITHUB + 'BuddyChewChew/Tubi/main/'
APSAT = 'https://www.apsattv.com/'
SERVICES = [('pluto', 'Pluto TV'), ('samsung', 'Samsung TV Plus'), ('plex', 'Plex'), ('tubi', 'Tubi'), ('roku', 'Roku Channel'), ('localnow', 'Local Now'),
            ('lg', 'LG Channels'), ('vizio', 'Vizio WatchFree+'), ('xumo', 'Xumo Play'), ('tcl', 'TCL channels'), ('vidaa', 'Hisense (VIDAA)'),
            ('firetv', 'Fire TV Channels'), ('whale', 'Whale TV+'), ('stirr', 'STIRR'), ('local', 'Local stations')]
WORLD = ('pluto', 'samsung', 'plex')
SMALL = {'pluto': ('PlutoTV', 'https://jmp2.uk/plu-%s.m3u8'), 'samsung': ('SamsungTVPlus', 'https://jmp2.uk/stvp-%s'),
         'plex': ('Plex', 'plex:%s'), 'roku': ('Roku', 'https://jmp2.uk/rok-%s.m3u8')}
# list, spare list, guide
BUILT = {'tubi': (TUBI + 'tubi_playlist.m3u', LISTS % 'tubi', TUBI + 'tubi_epg.xml'),
         'localnow': (FAST + 'localnow/localnow.m3u', APSAT + 'localnow.m3u', FAST + 'localnow/epg.xml'),
         'lg': (APSAT + 'uslg.m3u', FAST + 'lg/lg-channels.m3u', FAST + 'lg/epg.xml'),
         'vizio': (APSAT + 'vizio.m3u', LISTS % 'vizio', ''),
         'xumo': (APSAT + 'xumo.m3u', XUMO + 'xumo_playlist.m3u', XUMO + 'xumo_epg.xml.gz'),
         'tcl': (APSAT + 'tclplus.m3u', LISTS % 'tcl', ''), 'vidaa': (APSAT + 'vidaa.m3u', '', ''),
         'firetv': (APSAT + 'firetv.m3u', LISTS % 'firetv', ''), 'whale': (APSAT + 'whaletvplus_all.m3u', '', ''),
         'stirr': (LISTS % 'stirr', '', ''), 'local': (LISTS % 'local', '', '')}
FRESH = 2 * 3600
KINDS = [('local', 'Local news', r'local'), ('latino', 'En español', r'latin|espa|español|novela'), ('game', 'Game shows', r'game show'),
         ('anime', 'Anime and gaming', r'anime|gaming|game center'), ('scifi', 'Sci-fi and horror', r'sci|horror|scar'),
         ('kids', 'Kids', r'kid|famil|cartoon|toon|child|junior'),
         ('sport', 'Sports', r'sport|motor|football|soccer|nfl|nba|mlb|nhl|golf|racing|wrestl|poker|billiard|outdoor'),
         ('news', 'News', r'news|weather|noticia|business'), ('comedy', 'Comedy', r'comed|sitcom|laugh|stand.?up'),
         ('crime', 'Crime', r'crime|mystery|detective|court|law'), ('classic', 'Classic TV and westerns', r'classic|western|retro'),
         ('real', 'Reality', r'reality|competition|daytime'),
         ('nature', 'Nature and history', r'nature|animal|history|science|education|document|adventure'),
         ('home', 'Home and food', r'home|food|diy|garden|lifestyle|cook|travel'), ('music', 'Music', r'music|radio|ambian|vevo'),
         ('movie', 'Movies', r'movie|film|cine|thriller|action'), ('drama', 'Drama', r'drama|romance|series|binge'), ('more', 'More channels', r'')]
SHOWN = ['news', 'local', 'sport', 'movie', 'comedy', 'crime', 'drama', 'real', 'kids', 'anime', 'scifi', 'classic', 'game', 'nature', 'home', 'music', 'latino', 'more']


class Say(Exception):
    """A message for the person."""


def kind(c):
    for text in (c.get('g', ''), c['n']):
        for k, _, r in KINDS[:-1]:
            if re.search(r, text, re.I):
                return k
    return 'more'


def bare(name):
    name = re.sub(r'\([^)]*\)|\[[^\]]*\]', '', name.lower())
    return re.sub(r'[^a-z0-9]', '', re.sub(r'\b(tv|channel|the|hd)\b', '', name))


def get(url, wait=25):
    r = urllib.request.Request(url, headers={'User-Agent': AGENT, 'Accept-Encoding': 'gzip'})
    with urllib.request.urlopen(r, timeout=wait) as f:
        data = f.read()
    for _ in range(2):  # a packed file can also be sent packed
        if data[:2] == b'\x1f\x8b':
            data = gzip.decompress(data)
    return data


def first(*urls):
    why = None
    for u in urls:
        if u:
            try:
                return get(u)
            except OSError as e:
                why = e
    raise why or OSError('no address')


def m3u(text):
    out, at, name = [], {}, ''
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('#EXTINF'):
            at = {k.lower(): v for k, v in re.findall(r'([\w-]+)="([^"]*)"', line)}
            name = re.sub(r'"[^"]*"', '', line).partition(',')[2].strip() or at.get('tvg-name', '')
        elif line and not line.startswith('#') and name:
            if re.match(r'(?i)https?://', line):
                out.append({'n': re.sub(r'\s*(\((\d{3,4}[pi])\)|\[(Geo-blocked|Not 24/7)\])', '', name) or name, 'u': line, 'g': at.get('group-title', '').split(';')[0], 'l': at.get('tvg-logo', ''), 't': at.get('tvg-id', '')})
            at, name = {}, ''
    return out


def stamp(s):
    m = re.match(r'(\d{14})\s*([+-]\d{4})?', s or '')
    if not m:
        return 0
    t = _utc(m.group(1))
    z = m.group(2) or '+0000'
    return int(t - (int(z[1:3]) * 3600 + int(z[3:]) * 60) * (-1 if z[0] == '-' else 1))


def _utc(d):  # Kodi's Python sometimes breaks datetime.strptime, so this does without it
    return datetime(int(d[:4]), int(d[4:6]), int(d[6:8]), int(d[8:10]), int(d[10:12]), int(d[12:14]), tzinfo=timezone.utc).timestamp()


def xmltv(data, channels):
    now, want, names = time.time(), {}, {}
    for c in channels:
        want.setdefault(c.get('t') or '', []).append(c)
        names.setdefault(bare(c['n']), []).append(c)
    also = {}
    for _, e in ET.iterparse(io.BytesIO(data)):
        if e.tag == 'channel':
            if e.get('id') not in want:
                for d in e.findall('display-name'):
                    if bare(d.text or '') in names:
                        also[e.get('id')] = names[bare(d.text or '')]
                        break
            e.clear()
        elif e.tag == 'programme':
            a, b = stamp(e.get('start')), stamp(e.get('stop'))
            if b > now and a < now + 86400:
                for c in want.get(e.get('channel')) or also.get(e.get('channel')) or []:
                    c.setdefault('e', []).append([a, b, (e.findtext('title') or '').strip()])
            e.clear()
    for c in channels:
        c.get('e', []).sort()


def service(data, country, link):
    """The lists of i.mjh.nz, which have the guide in them."""
    o, now, out = json.loads(data.decode('utf-8')), time.time(), []

    def take(cs, check):
        for i, c in cs.items():
            if c.get('license_url') or check and country and country not in (c.get('regions') or [country]):
                continue
            p, e = c.get('programs') or [], []
            for k, x in enumerate(p):
                end = p[k + 1][0] if k + 1 < len(p) else x[0] + 3600
                if end > now and x[0] < now + 86400:
                    e.append([x[0], end, x[1] or ''])
            out.append({'i': i, 'n': (c.get('name') or i).strip(), 'u': link % i, 'g': c.get('group') or (c.get('groups') or [''])[0], 'l': c.get('logo') or '', 'd': c.get('description') or '', 'e': e})
    if o.get('channels'):
        take(o['channels'], True)
    if country and o.get('regions'):
        take((o['regions'].get(country) or {}).get('channels') or {}, False)
    return out


class Store:
    """Keeps the lists on the box, so that menus open quickly and still work when a list is down."""

    def __init__(self, folder, country, log=print):
        self.folder, self.country, self.log, self.held, self._where = folder, country, log, {}, None
        os.makedirs(folder, exist_ok=True)

    def path(self, name):
        return os.path.join(self.folder, name + '.json')

    def read(self, name):
        try:
            with open(self.path(name), encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def write(self, name, value):
        part = self.path(name) + '.part'
        with open(part, 'w', encoding='utf-8') as f:
            json.dump(value, f, separators=(',', ':'))
        os.replace(part, self.path(name))

    def age(self, name):
        try:
            a = time.time() - os.path.getmtime(self.path(name))
            return a if a >= 0 else 1e9
        except OSError:
            return 1e9

    def where(self):
        """The addresses on the owner's GitHub, so that a list that moves needs no new add-on."""
        if self._where is None:
            if self.age('sources') > 3 * 3600:
                try:
                    o = json.loads(get(WHERE, 12).decode('utf-8'))
                    if isinstance(o, dict):
                        self.write('sources', o)
                except (OSError, ValueError) as e:
                    self.log('addresses: %r' % e)
            self._where = self.read('sources') or {}
        return self._where

    def at(self, key, built):
        u = (self.where().get('lists') or {}).get(key) or ''
        return '' if u == 'none' else u if u.startswith('https://') else built

    def services(self):
        l = [s for s in SERVICES if self.country == 'us' or s[0] in WORLD]
        if self.country == 'us':
            l += [(x['k'], x['n']) for x in self.where().get('extra') or [] if re.match(r'x_[a-z0-9]{1,20}$', str(x.get('k'))) and x.get('n')]
        return l

    def name(self, k):
        return dict(self.services()).get(k, k)

    def file(self, k):
        return k + '-' + self.country

    def fetch(self, k):
        if k in SMALL:
            name, link = SMALL[k]
            data = first(self.at('services.list', 'https://i.mjh.nz/%s/.channels.json.gz') % name,
                         self.at('services.spare', GITHUB + 'matthuisman/i.mjh.nz/master/%s/.channels.json.gz') % name)
            return service(data, None if k == 'roku' else self.country, link if k == 'plex' else self.at(k + '.link', link))
        a, b, g = BUILT.get(k, ('', '', ''))
        l = m3u(first(self.at(k + '.list', a), self.at(k + '.spare', b)).decode('utf-8', 'replace'))
        g = self.at(k + '.guide', g)
        if g:
            try:
                xmltv(get(g), l)
            except (OSError, ET.ParseError) as e:
                self.log('%s guide: %r' % (k, e))
        seen = {}
        for c in l:
            if k == 'localnow' and 'Cit' in c['g'] or k == 'local':
                c['g'] = 'Local news'
            i = c.get('t') or bare(c['n']) or 'x'
            seen[i] = seen.get(i, 0) + 1
            c['i'] = i if seen[i] == 1 else '%s~%d' % (i, seen[i])
        return l

    def load(self, k, fresh=False):
        """The channels of one service."""
        if k in self.held and not fresh:
            return self.held[k]
        l = None if fresh or self.age(self.file(k)) > FRESH else self.read(self.file(k))
        if not l:
            try:
                l = self.fetch(k)
                if not l:
                    raise OSError('empty')
                self.write(self.file(k), l)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
                self.log('%s: %r' % (k, e))
                l = self.read(self.file(k))
                if not l:
                    raise Say('%s has no channels right now. Try again later.' % self.name(k))
        for c in l:
            c['s'] = k
        self.held[k] = l
        return l

    def own(self, x, fresh=False):
        """A playlist of the person: an M3U link or file, or Xtream codes."""
        k = x['k']
        l = None if fresh or self.age(k) > FRESH else self.read(k)
        if not l:
            try:
                if x.get('host'):
                    q = x['host'] + '/player_api.php?' + urllib.parse.urlencode({'username': x['user'], 'password': x['pass']}) + '&action='
                    g = {str(c.get('category_id')): c.get('category_name') or '' for c in json.loads(get(q + 'get_live_categories').decode('utf-8', 'replace')) or []}
                    l = [{'i': str(c['stream_id']), 'n': (c.get('name') or 'Channel').strip(), 'u': '%s/live/%s/%s/%s.ts' % (x['host'], urllib.parse.quote(x['user']), urllib.parse.quote(x['pass']), c['stream_id']),
                          'g': g.get(str(c.get('category_id')), ''), 'l': c.get('stream_icon') or ''} for c in json.loads(get(q + 'get_live_streams').decode('utf-8', 'replace'))]
                else:
                    if re.match(r'(?i)https?://', x['u']):
                        t = get(x['u'])
                    else:
                        import xbmcvfs
                        f = xbmcvfs.File(x['u'])
                        t = bytes(f.readBytes())
                        f.close()
                    l, seen = m3u(t.decode('utf-8', 'replace')), {}
                    for c in l:
                        i = c.get('t') or bare(c['n']) or 'x'
                        seen[i] = seen.get(i, 0) + 1
                        c['i'] = i if seen[i] == 1 else '%s~%d' % (i, seen[i])
                        c['raw'] = not re.search(r'(?i)m3u8', c['u'])
                if not l:
                    raise OSError('empty')
                self.write(k, l)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
                self.log('own list: %s' % type(e).__name__)
                l = self.read(k)
                if not l:
                    raise Say('%s did not load. Check the address and the login.' % x['n'])
        for c in l:
            c['s'] = k
        return l

    def borrow(self, l, got):
        """Services without a guide use the guide of the same channel on another service."""
        now, has = time.time(), {}
        for o in got:
            for c in o:
                if c.get('e') and not c.get('b'):
                    has.setdefault(bare(c['n']), c)
        for c in l:
            if not any(x[1] > now for x in c.get('e') or []):
                o = has.get(bare(c['n'])) if len(bare(c['n'])) > 3 else None
                if o:
                    c['e'], c['l'], c['b'] = o['e'], c.get('l') or o.get('l', ''), self.name(o['s'])


def plex(part):
    """A guest, the same as on Plex's own web page without signing in."""
    me = uuid.uuid4().hex
    r = urllib.request.Request('https://clients.plex.tv/api/v2/users/anonymous?' + urllib.parse.urlencode({'X-Plex-Product': 'Plex Web', 'X-Plex-Client-Identifier': me}), data=b'', method='POST',
                               headers={'Accept': 'application/json', 'User-Agent': AGENT, 'X-Plex-Product': 'Plex Web', 'X-Plex-Platform': 'Web', 'X-Plex-Client-Identifier': me})
    with urllib.request.urlopen(r, timeout=15) as f:
        token = json.loads(f.read().decode('utf-8'))['authToken']
    return 'https://epg.provider.plex.tv/library/parts/%s/?X-Plex-Token=%s' % (part, urllib.parse.quote(token))
