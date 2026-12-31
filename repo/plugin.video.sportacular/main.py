import json, os, re, socket, sys, time
from urllib.parse import urlencode, parse_qsl, quote
from urllib.request import Request, urlopen
import xbmc, xbmcaddon, xbmcgui, xbmcplugin, xbmcvfs
from backup import open_backup
import free_lists
from free_lists import LISTS

BASE, HANDLE = sys.argv[0], int(sys.argv[1])
ADDON = xbmcaddon.Addon()
FOLDER = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
FILE = os.path.join(FOLDER, 'data.json')
UA = 'Mozilla/5.0 (QtEmbedded; U; Linux; C) AppleWebKit/533.3 (KHTML, like Gecko) MAG200 stbapp Safari/533.3'
TYPES = [('xtream', 'Xtream Codes'), ('m3u', 'M3U playlist'), ('stalker', 'Stalker portal')]
FIELDS = {'xtream': [('host', 'Server (http://host:port)'), ('user', 'Username'), ('pass', 'Password')],
          'm3u': [('url', 'M3U link')], 'stalker': [('host', 'Portal URL'), ('mac', 'MAC address')]}
KIND = {'live': ('get_live_categories', 'get_live_streams'), 'movie': ('get_vod_categories', 'get_vod_streams'),
        'series': ('get_series_categories', 'get_series')}
dialog = xbmcgui.Dialog()

def load():
    d = {'lists': [], 'favs': [], 'cur': None, 'opt': {'fmt': 'ts'}}
    try:
        with open(FILE, encoding='utf-8') as f: d.update(json.load(f))
    except (OSError, ValueError): pass
    return d
DB = load()

def save():
    os.makedirs(FOLDER, exist_ok=True)
    with open(FILE, 'w', encoding='utf-8') as f: json.dump(DB, f)

def playlist(i=None):
    i = i or DB['cur']
    found = [l for l in DB['lists'] if str(l['id']) == str(i)]
    return found[0] if found else (DB['lists'][0] if DB['lists'] else None)

def get(url, headers=None):
    req = Request(url, headers=headers or {'User-Agent': 'SportacularTV/5.0'})
    with urlopen(req, timeout=30) as r: return r.read().decode('utf-8', 'replace')

def api(a, **q):
    return json.loads(get(a['host'] + '/player_api.php?' + urlencode(dict(username=a['user'], password=a['pass'], **q))))

_sess = {}
def stalker(a, type_, action, **extra):
    base = re.sub(r'/(c|c/index\.html)$', '', a['host'])
    ref = re.sub(r'/(portal\.php|server/load\.php)$', '', base) + '/c/'
    def call(url, token, t, ac, ex):
        hd = {'User-Agent': UA, 'X-User-Agent': 'Model: MAG250; Link: WiFi', 'Referer': ref,
              'Cookie': 'mac=%s; stb_lang=en; timezone=UTC' % quote(a['mac'])}
        if token: hd['Authorization'] = 'Bearer ' + token
        return json.loads(get(url + '?' + urlencode(dict(type=t, action=ac, JsHttpRequest='1-xml', **ex)), hd))['js']
    if a['id'] not in _sess:
        urls = [base] if base.endswith('.php') else [base + p for p in ('/portal.php', '/server/load.php', '/stalker_portal/server/load.php')]
        for url in urls:
            try:
                token = call(url, None, 'stb', 'handshake', {})['token']
                call(url, token, 'stb', 'get_profile', {})
                _sess[a['id']] = (url, token); break
            except Exception: pass
        else: raise IOError('portal refused')
    url, token = _sess[a['id']]
    return call(url, token, type_, action, extra)

def m3u(a):
    out, c = [], None
    for line in get(a['url']).split('\n'):
        line = line.strip()
        if line.startswith('#EXTINF'):
            cut = line.rfind('",')
            logo, group = re.search(r'tvg-logo="([^"]*)"', line), re.search(r'group-title="([^"]*)"', line)
            c = dict(list=a['id'], kind='live', name=line[cut+2:] if cut > 0 else line.split(',', 1)[-1],
                     logo=logo.group(1) if logo else '', group=(group.group(1) if group else '') or 'Other')
        elif c and line and not line.startswith('#'):
            c['url'] = line; out.append(c); c = None
    return out

def xrow(a, k):
    return lambda x: dict(list=a['id'], kind=k, name=str(x.get('name') or 'Untitled'),
        logo=x.get('stream_icon') or x.get('cover') or '',
        **({'series': x['series_id']} if k == 'series' else
           {'sid': x['stream_id'], 'ext': x.get('container_extension') or 'mp4'}))

def srow(a, k):
    def row(x):
        logo = str(x.get('logo') or x.get('screenshot_uri') or '')
        return dict(list=a['id'], kind=k, name=x.get('name') or 'Untitled', cmd=x.get('cmd'),
                    logo=logo if logo.startswith('http') else '')
    return row

def item(label, folder=True, art=None, menu=None, **q):
    li = xbmcgui.ListItem(label)
    li.setArt({'thumb': art or ADDON.getAddonInfo('icon'), 'fanart': ADDON.getAddonInfo('fanart')})
    if menu: li.addContextMenuItems([(t, 'RunPlugin(%s?%s)' % (BASE, urlencode(p))) for t, p in menu])
    if not folder and q.get('do') == 'play': li.setProperty('IsPlayable', 'true')
    xbmcplugin.addDirectoryItem(HANDLE, BASE + '?' + urlencode(q), li, folder)

def done(): xbmcplugin.endOfDirectory(HANDLE)
def refresh(): xbmc.executebuiltin('Container.Refresh')

def key(r): return (str(r.get('list')), r.get('kind'), r['name'])

def rows(items):
    faved = {key(f) for f in DB['favs']}
    for r in items:
        star = key(r) in faved
        menu = [('Remove favorite' if star else 'Add favorite', {'do': 'fav', 'r': json.dumps(r)})]
        label = ('★ ' if star else '') + r['name']
        if r.get('series'): item(label, art=r.get('logo'), menu=menu, do='episodes', r=json.dumps(r))
        else: item(label, False, r.get('logo'), menu, do='play', r=json.dumps(r))

def root():
    qr = lambda: item('Add playlist with your phone (QR code)', False, do='phone')
    if not DB['lists']: qr()
    for k, t in (('live', 'Live TV'), ('movie', 'Movies'), ('series', 'Series')): item(t, do='section', k=k)
    item('Free channels', do='free'); item('Search', do='search'); item('Favorites', do='favs'); item('Playlists', do='playlists')
    if DB['lists']: qr()
    item('Account', False, do='account'); item('Restore from app backup code', False, do='restore')
    item('Live format: ' + DB['opt'].get('fmt', 'ts').upper(), False, do='format'); done()

def section(a, k, cat=None, page='1'):
    if a['type'] == 'm3u':
        if k != 'live': dialog.notification('Sportacular TV', 'M3U playlists show under Live TV only')
        elif cat is None:
            for g in dict.fromkeys(c['group'] for c in m3u(a)): item(g, do='section', k=k, cat=g)
        else: rows(c for c in m3u(a) if c['group'] == cat)
    elif a['type'] == 'stalker':
        if k == 'series': dialog.notification('Sportacular TV', 'Series are not supported for Stalker')
        elif cat is None:
            for g in stalker(a, 'itv', 'get_genres') if k == 'live' else stalker(a, 'vod', 'get_categories'):
                item(g['title'], do='section', k=k, cat=g['id'])
        elif k == 'live':
            rows(srow(a, k)(c) for c in stalker(a, 'itv', 'get_all_channels')['data'] if cat == '*' or str(c.get('tv_genre_id')) == cat)
        else:
            p = int(page); res = stalker(a, 'vod', 'get_ordered_list', category=cat, p=p)
            rows(map(srow(a, k), res.get('data') or []))
            if p * int(res.get('max_page_items') or 14) < int(res.get('total_items') or 0):
                item('Next page', do='section', k=k, cat=cat, page=p + 1)
    else:
        cats, streams = KIND[k]
        if cat is None:
            for x in api(a, action=cats): item(x['category_name'], do='section', k=k, cat=x['category_id'])
        else: rows(map(xrow(a, k), api(a, action=streams, category_id=cat)))
    done()

def free(i=None, cat=None, find=None):
    if i is None:
        for n, name in free_lists.shown(): item(name, menu=[('Remove this list', {'do': 'freedel', 'i': n})], do='free', i=n)
        item('Remove or bring back lists', False, do='freepick')
        return done()
    q = dialog.input('Search').strip().lower() if find else None
    if find and not q: return done()
    found = m3u({'id': 'free' + i, 'url': LISTS[int(i)][1]})
    if q: rows(c for c in found if q in c['name'].lower())
    elif cat is not None: rows(c for c in found if c['group'] == cat)
    else:
        item('Search', do='free', i=i, find=1)
        for g in dict.fromkeys(c['group'] for c in found): item(g, do='free', i=i, cat=g)
    done()

def episodes(r):
    a = playlist(r['list'])
    d = api(a, action='get_series_info', series_id=r['series'])
    groups = d.get('episodes') or {}
    groups = groups.values() if isinstance(groups, dict) else groups
    rows(dict(list=a['id'], kind='series', sid=e['id'], ext=e.get('container_extension') or 'mp4', logo=r.get('logo'),
              name='%s S%s E%s %s' % (r['name'], e.get('season'), e.get('episode_num'), e.get('title') or ''))
         for g in groups for e in g)
    done()

def stream(r):
    a, ua = playlist(r.get('list')), ''
    if r.get('cmd'):
        res = stalker(a, 'itv' if r['kind'] == 'live' else 'vod', 'create_link', cmd=r['cmd'])
        url, ua = res['cmd'].split(' ')[-1], UA
    elif r.get('url'): url = r['url']
    else:
        ext = DB['opt'].get('fmt', 'ts') if r['kind'] == 'live' else r['ext']
        url = '%s/%s/%s/%s/%s.%s' % (a['host'], r['kind'], quote(a['user'], safe=''), quote(a['pass'], safe=''), r['sid'], ext)
    return url + ('|User-Agent=' + quote(ua) if ua else '')

def search():
    a = playlist(); q = dialog.input('Search').strip().lower()
    if not q: return done()
    found = []
    if a['type'] == 'm3u': found = m3u(a)
    elif a['type'] == 'stalker':
        found = [srow(a, 'live')(c) for c in stalker(a, 'itv', 'get_all_channels')['data']]
        found += map(srow(a, 'movie'), stalker(a, 'vod', 'get_ordered_list', search=q, p=1, category='*').get('data') or [])
    else:
        for k in KIND:
            try: found += map(xrow(a, k), api(a, action=KIND[k][1]))
            except Exception: pass
    rows(r for r in found if q in r['name'].lower()); done()

def playlists():
    cur = playlist()
    for l in DB['lists']:
        item(('✔ ' if l is cur else '') + l['name'], False, menu=[('Edit', {'do': 'edit', 'id': l['id']}),
             ('Delete', {'do': 'delete', 'id': l['id']})], do='use', id=l['id'])
    item('+ Add playlist with your phone (QR code)', False, do='phone')
    item('+ Add playlist', False, do='edit'); done()

def edit(i=None):
    old = playlist(i) if i else None
    if old: kind = old['type']
    else:
        n = dialog.select('Add playlist', ['Use my phone (QR code)', 'Use my phone (web address, no QR code)'] + [t for _, t in TYPES])
        if n < 0: return
        if n in (0, 1): return phone(n == 0)
        kind = TYPES[n - 2][0]
    v = {'id': old['id'] if old else int(time.time() * 1000), 'type': kind}
    for k, label in [('name', 'Name this playlist')] + FIELDS[kind]:
        v[k] = dialog.input(label, (old or {}).get(k, '')).strip()
        if not v[k] and k != 'name': return
    if 'host' in v:
        v['host'] = v['host'].rstrip('/')
        if '://' not in v['host']: v['host'] = 'http://' + v['host']
    if 'mac' in v: v['mac'] = v['mac'].upper()
    v['name'] = v['name'] or 'Playlist %d' % (len(DB['lists']) + 1)
    DB['lists'] = [v if l is old else l for l in DB['lists']] if old else DB['lists'] + [v]
    DB['cur'] = v['id']; save(); refresh()

def phone(qr=True):
    import phone_setup
    def check(v):
        same = lambda l: l.get('type') == v['type'] and all(l.get(k) == v[k] for k, _ in FIELDS[v['type']])
        return 'That playlist is already added.' if any(map(same, load()['lists'])) else ''
    v = phone_setup.ask('Sportacular TV', check, qr)
    if not v: return
    DB.update(load())
    v['id'] = int(time.time() * 1000)
    v['name'] = v['name'] or 'Playlist %d' % (len(DB['lists']) + 1)
    DB['lists'].append(v); DB['cur'] = v['id']; save()
    dialog.notification('Sportacular TV', 'Playlist added: ' + v['name']); refresh()

def account():
    a = playlist(); lines = ['Playlist: ' + a['name'], 'Type: ' + a['type']]
    if a['type'] == 'xtream':
        u = api(a)['user_info']
        lines += ['Status: %s' % u.get('status'), 'Expires: ' + (time.strftime('%d %b %Y', time.localtime(int(u['exp_date']))) if u.get('exp_date') else 'No expiry date'),
                  'Connections: %s of %s' % (u.get('active_cons'), u.get('max_connections'))]
    dialog.ok('Account', '\n'.join(lines))

def restore():
    code = dialog.input('5-digit code shown in the app', type=xbmcgui.INPUT_NUMERIC)
    if len(code) != 5: return
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1); s.settimeout(5)
    try:
        s.sendto(('SPTV ' + code).encode(), ('255.255.255.255', 47815))
        blob = s.recvfrom(65535)[0]
        d = json.loads(open_backup(blob, code))
    except (OSError, ValueError):
        return dialog.ok('Restore', 'Code not found. Keep the app on its code screen, on the same network.')
    finally: s.close()
    DB.update(lists=d.get('lists') or [], favs=d.get('favs') or [], opt=d.get('opt') or {'fmt': 'ts'}, cur=None)
    save(); dialog.ok('Restore', 'Restored %d playlist(s).' % len(DB['lists'])); refresh()

def run():
    p = dict(parse_qsl(sys.argv[2][1:])); do = p.get('do')
    r = json.loads(p['r']) if 'r' in p else None
    if not do: return root()
    if do in ('section', 'search', 'account') and not playlist():
        dialog.ok('Sportacular TV', 'Add a playlist first (Playlists menu).')
        return None if do == 'account' else done()
    if do == 'section': section(playlist(), p['k'], p.get('cat'), p.get('page', '1'))
    elif do == 'free': free(p.get('i'), p.get('cat'), p.get('find'))
    elif do in ('freedel', 'freepick'):
        if free_lists.remove(p['i']) if do == 'freedel' else free_lists.choose(): refresh()
    elif do == 'episodes': episodes(r)
    elif do == 'play': xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=stream(r)))
    elif do == 'search': search()
    elif do == 'favs': rows(DB['favs']); done()
    elif do == 'fav':
        kept = [f for f in DB['favs'] if key(f) != key(r)]
        DB['favs'] = kept if len(kept) != len(DB['favs']) else kept + [r]; save(); refresh()
    elif do == 'playlists': playlists()
    elif do == 'use': DB['cur'] = p['id']; save(); refresh()
    elif do == 'edit': edit(p.get('id'))
    elif do == 'delete':
        if dialog.yesno('Delete', 'Delete this playlist?'):
            DB['lists'] = [l for l in DB['lists'] if str(l['id']) != p['id']]
            DB['favs'] = [f for f in DB['favs'] if str(f.get('list')) != p['id']]; save(); refresh()
    elif do == 'phone': phone()
    elif do == 'account': account()
    elif do == 'restore': restore()
    elif do == 'format':
        DB['opt']['fmt'] = 'm3u8' if DB['opt'].get('fmt', 'ts') == 'ts' else 'ts'; save(); refresh()

try: run()
except Exception as e:
    xbmc.log('Sportacular TV: %s' % type(e).__name__, xbmc.LOGERROR)
    dialog.ok('Sportacular TV', 'Could not connect. Check this playlist.')
    if dict(parse_qsl(sys.argv[2][1:])).get('do') == 'play':
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
    else: xbmcplugin.endOfDirectory(HANDLE, False)
