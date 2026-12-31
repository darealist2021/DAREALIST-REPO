import json, re, sys
from urllib.parse import urlencode, parse_qsl, quote
from urllib.request import Request, urlopen
import xbmc, xbmcaddon, xbmcgui, xbmcplugin, xbmcvfs
import free_lists
from free_lists import LISTS

BASE, HANDLE = sys.argv[0], int(sys.argv[1])
ADDON = xbmcaddon.Addon()
UA = 'Mozilla/5.0 (QtEmbedded; U; Linux; C) AppleWebKit/533.3 (KHTML, like Gecko) MAG200 stbapp Safari/533.3'
SLOT = ''
FREE = ''  # number of the free list being shown, if any


def cfg(key):
    return ADDON.getSetting(key + SLOT).strip()


def fetch(url, headers=None):
    req = Request(url, headers=headers or {'User-Agent': 'VLC/3.0'})
    with urlopen(req, timeout=30) as r:
        return r.read().decode('utf-8', 'replace')


def web(url):
    return url if '://' in url else 'http://' + url


def add(label, params, art='', folder=True, menu=None):
    if SLOT:
        params = dict(params, n=SLOT)
    if FREE:
        params = dict(params, f=FREE)
    item = xbmcgui.ListItem(label)
    art = art or ADDON.getAddonInfo('icon')
    item.setArt({'thumb': art, 'icon': art, 'fanart': ADDON.getAddonInfo('fanart')})
    if menu:
        item.addContextMenuItems(menu)
    if not folder:
        item.setProperty('IsPlayable', 'true')
        item.getVideoInfoTag().setTitle(label)
    xbmcplugin.addDirectoryItem(HANDLE, BASE + '?' + urlencode(params), item, folder)


def play(url):
    xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=url))


def ask():
    return xbmcgui.Dialog().input('Search').lower()


# ---------- M3U ----------
def m3u_entries():
    src = LISTS[int(FREE)][1] if FREE else cfg('m3u')
    if re.match(r'https?://', src):
        text = fetch(src)
    else:
        f = xbmcvfs.File(src)
        text = f.read()
        f.close()
    info = None
    for line in text.splitlines():
        line = line.strip().lstrip('\ufeff')
        if line.startswith('#EXTINF'):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', line))
            name = re.sub(r'[\w-]+="[^"]*"', '', line).split(',', 1)[-1].strip()
            info = {'name': name or 'Channel', 'logo': attrs.get('tvg-logo', ''), 'group': attrs.get('group-title') or 'Other'}
        elif line.startswith('#EXTGRP:') and info:
            info['group'] = line[8:].strip()
        elif line and not line.startswith('#') and info:
            info['url'] = line
            yield info
            info = None


def m3u(p):
    if p['a'] == 'root':
        add('[Search]', {'t': 'm3u', 'a': 'search'})
        for g in dict.fromkeys(e['group'] for e in m3u_entries()):
            add(g, {'t': 'm3u', 'a': 'group', 'g': g})
    else:
        q = ask() if p['a'] == 'search' else None
        for e in m3u_entries():
            if (q and q in e['name'].lower()) or (p['a'] == 'group' and e['group'] == p['g']):
                add(e['name'], {'t': 'url', 'u': e['url']}, e['logo'], False)


# ---------- Xtream Codes ----------
def x_base():
    return web(cfg('x_url')).rstrip('/')


def x_api(**extra):
    q = dict(username=cfg('x_user'), password=cfg('x_pass'), **extra)
    return json.loads(fetch(x_base() + '/player_api.php?' + urlencode(q)))


def x_stream(kind, sid, ext):
    return '%s/%s/%s/%s/%s.%s' % (x_base(), kind, quote(cfg('x_user'), safe=''), quote(cfg('x_pass'), safe=''), sid, ext)


X = {'live': ('get_live_categories', 'get_live_streams'), 'movie': ('get_vod_categories', 'get_vod_streams'), 'series': ('get_series_categories', 'get_series')}


def xtream(p):
    a = p['a']
    if a == 'root':
        if str(x_api().get('user_info', {}).get('auth')) != '1':
            raise ValueError('Login rejected. Check the server, username and password.')
        for label, k in (('Live TV', 'live'), ('Movies', 'movie'), ('Series', 'series')):
            add(label, {'t': 'xtream', 'a': 'cats', 'k': k})
    elif a == 'cats':
        add('[Search]', {'t': 'xtream', 'a': 'list', 'k': p['k'], 's': '1'})
        for c in x_api(action=X[p['k']][0]):
            add(c['category_name'], {'t': 'xtream', 'a': 'list', 'k': p['k'], 'c': c['category_id']})
    elif a == 'list':
        k = p['k']
        q = ask() if p.get('s') else None
        if q == '':
            return
        extra = {'category_id': p['c']} if 'c' in p else {}
        for s in x_api(action=X[k][1], **extra):
            name = str(s.get('name') or 'Untitled')
            if q and q not in name.lower():
                continue
            art = s.get('stream_icon') or s.get('cover') or ''
            if k == 'series':
                add(name, {'t': 'xtream', 'a': 'series', 'id': s['series_id']}, art)
            else:
                ext = 'ts' if k == 'live' else s.get('container_extension') or 'mp4'
                add(name, {'t': 'url', 'u': x_stream(k, s['stream_id'], ext)}, art, False)
    elif a == 'series':
        eps = x_api(action='get_series_info', series_id=p['id']).get('episodes') or {}
        seasons = eps.values() if isinstance(eps, dict) else eps
        for season in seasons:
            for e in season:
                label = 'S%sE%s - %s' % (e.get('season', '?'), e.get('episode_num', '?'), e.get('title', ''))
                add(label, {'t': 'url', 'u': x_stream('series', e['id'], e.get('container_extension') or 'mp4')}, '', False)


# ---------- Stalker portal ----------
class Stalker:
    def __init__(self):
        url = web(cfg('s_url')).rstrip('/')
        url = re.sub(r'/(c|c/index\.html)$', '', url)
        self.mac = cfg('s_mac').upper()
        self.token = ''
        paths = [url] if url.endswith('.php') else [url + '/portal.php', url + '/server/load.php', url + '/stalker_portal/server/load.php']
        self.referer = re.sub(r'/(portal\.php|server/load\.php)$', '', url) + '/c/'
        for path in paths:
            self.api = path
            try:
                self.token = self.call('stb', 'handshake')['token']
                break
            except Exception:
                continue
        if not self.token:
            raise ValueError('Portal did not answer. Check the URL and MAC address.')
        self.call('stb', 'get_profile')

    def call(self, kind, action, **extra):
        q = dict(type=kind, action=action, JsHttpRequest='1-xml', **extra)
        headers = {'User-Agent': UA, 'X-User-Agent': 'Model: MAG250; Link: WiFi', 'Referer': self.referer,
                   'Cookie': 'mac=%s; stb_lang=en; timezone=UTC' % quote(self.mac)}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        return json.loads(fetch(self.api + '?' + urlencode(q), headers))['js']


def stalker(p):
    s, a = Stalker(), p['a']
    if a == 'root':
        add('Live TV', {'t': 'stalker', 'a': 'cats', 'k': 'itv'})
        add('Movies', {'t': 'stalker', 'a': 'cats', 'k': 'vod'})
    elif a == 'cats':
        k = p['k']
        add('[Search]', {'t': 'stalker', 'a': 'list', 'k': k, 'c': '*', 's': '1'})
        cats = s.call(k, 'get_genres' if k == 'itv' else 'get_categories')
        for c in cats:
            add(c.get('title', '?'), {'t': 'stalker', 'a': 'list', 'k': k, 'c': c['id']})
    elif a == 'list':
        k, page = p['k'], int(p.get('p', 1))
        q = p.get('q') or (ask() if p.get('s') else '')
        if p.get('s') and not q:
            return
        extra = {'genre' if k == 'itv' else 'category': p['c'], 'p': page}
        if q:
            extra['search'] = q
        res = s.call(k, 'get_ordered_list', **extra)
        for c in res.get('data', []):
            name = c.get('name', '?')
            if q and q not in name.lower():
                continue
            logo = c.get('logo') or c.get('screenshot_uri') or ''
            if not logo.startswith('http'):
                logo = ''
            add(name, {'t': 'splay', 'k': k, 'cmd': c.get('cmd', '')}, logo, False)
        per = int(res.get('max_page_items') or 14)
        if page * per < int(res.get('total_items') or 0):
            add('[Next page]', {'t': 'stalker', 'a': 'list', 'k': k, 'c': p['c'], 'p': page + 1, 'q': q})


def stalker_play(p):
    res = Stalker().call(p['k'], 'create_link', cmd=p['cmd'])
    url = res.get('cmd', '').split()[-1]
    play(url + '|' + urlencode({'User-Agent': UA}))


# ---------- add from phone ----------
SLOTS = ['', '2', '3', '4', '5']


def phone_values(v):
    if v['type'] == 'xtream':
        return 'x', {'x_url': v['host'], 'x_user': v['user'], 'x_pass': v['pass']}
    if v['type'] == 'stalker':
        return 's', {'s_url': v['host'], 's_mac': v['mac']}
    return 'm3u', {'m3u': v['url']}


def phone_slot(v):
    values = phone_values(v)[1]
    if any(all(ADDON.getSetting(k + n) == x for k, x in values.items()) for n in SLOTS):
        raise ValueError('That playlist is already added.')
    for n in SLOTS:
        if not any(ADDON.getSetting(k + n).strip() for k in values):
            return n
    raise ValueError('All 5 places for this type are full. Clear one in Set up accounts first.')


def phone_check(v):
    try:
        phone_slot(v)
    except ValueError as e:
        return str(e)
    return ''


def phone(qr=True):
    import phone_setup
    v = phone_setup.ask('STREAM ZONE IPTV', phone_check, qr)
    if not v:
        return
    slot = phone_slot(v)
    prefix, values = phone_values(v)
    for k, x in values.items():
        ADDON.setSetting(k + slot, x)
    ADDON.setSetting(prefix + '_name' + slot, v['name'])
    xbmcgui.Dialog().notification('STREAM ZONE IPTV', 'Playlist added')
    xbmc.executebuiltin('Container.Refresh')


# ---------- menu ----------
def accounts():
    global SLOT
    kinds = (('m3u', 'm3u', 'M3U Playlist', ('m3u',)), ('xtream', 'x', 'Xtream Codes', ('x_url', 'x_user')), ('stalker', 's', 'Stalker Portal', ('s_url', 's_mac')))
    found = []
    for kind, prefix, label, need in kinds:
        for n in range(1, 6):
            SLOT = '' if n == 1 else str(n)
            if all(cfg(k) for k in need):
                found.append((kind, SLOT, cfg(prefix + '_name') or '%s %d' % (label, n)))
    SLOT = ''
    return found


def main():
    global ADDON, SLOT, FREE
    p = dict(parse_qsl(sys.argv[2][1:]))
    t = p.get('t')
    SLOT = p.get('n', '')
    FREE = p.get('f', '')
    if t == 'url':
        return play(p['u'])
    if t == 'splay':
        return stalker_play(p)
    if t == 'restore':
        import restore
        restore.run(ADDON, xbmcgui.Dialog())
        return xbmc.executebuiltin('Container.Refresh')
    if t in ('freedel', 'freepick'):
        if free_lists.remove(p['i']) if t == 'freedel' else free_lists.choose():
            xbmc.executebuiltin('Container.Refresh')
        return
    if t == 'phone':
        return phone()
    if t == 'settings':
        n = xbmcgui.Dialog().select('Set up accounts', ['Use my phone (QR code)', 'Use my phone (web address, no QR code)', 'Type it in / edit accounts'])
        if n in (0, 1):
            return phone(n == 0)
        if n < 0:
            return
        return ADDON.openSettings()
    if t == 'free':
        for i, name in free_lists.shown():
            add(name, {'t': 'm3u', 'a': 'root', 'f': i}, menu=[('Remove this list', 'RunPlugin(%s?t=freedel&i=%d)' % (BASE, i))])
        xbmcplugin.addDirectoryItem(HANDLE, BASE + '?t=freepick', xbmcgui.ListItem('Remove or bring back lists'), False)
    elif t:
        {'m3u': m3u, 'xtream': xtream, 'stalker': stalker}[t](p)
    else:
        found = accounts()
        qr = (HANDLE, BASE + '?t=phone', xbmcgui.ListItem('Add playlist with your phone (QR code)'), False)
        if not found:
            xbmcplugin.addDirectoryItem(*qr)
        for kind, slot, name in found:
            SLOT = slot
            add(name, {'t': kind, 'a': 'root'})
        SLOT = ''
        add('Free channels', {'t': 'free'})
        if found:
            xbmcplugin.addDirectoryItem(*qr)
        xbmcplugin.addDirectoryItem(HANDLE, BASE + '?t=restore', xbmcgui.ListItem('Restore from app share code'), False)
        item = xbmcgui.ListItem('Set up accounts')
        xbmcplugin.addDirectoryItem(HANDLE, BASE + '?t=settings', item, False)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=False)


try:
    main()
except Exception as e:
    xbmc.log('STREAM ZONE IPTV: %s' % type(e).__name__, xbmc.LOGERROR)
    msg = str(e) if isinstance(e, ValueError) and not isinstance(e, json.JSONDecodeError) else 'Could not connect. Check your details and internet connection.'
    xbmcgui.Dialog().ok('STREAM ZONE IPTV', msg)
    params = sys.argv[2]
    if 't=url' in params or 't=splay' in params:
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
    else:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
