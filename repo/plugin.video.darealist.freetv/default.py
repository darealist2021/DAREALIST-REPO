import json, os, re, sys
from urllib.parse import urlencode, parse_qsl, quote
from urllib.request import Request, urlopen
import xbmc, xbmcaddon, xbmcgui, xbmcplugin, xbmcvfs
import free_lists

BASE, HANDLE = sys.argv[0], int(sys.argv[1])
ROWS = 50
FREE = 'mediatype:movies AND licenseurl:*publicdomain*'
MENU = [
    ('Movies', 'collection:feature_films'),
    ('Comedy', 'collection:feature_films AND subject:comedy'),
    ('Horror', 'collection:feature_films AND subject:horror'),
    ('Western', 'collection:feature_films AND subject:western'),
    ('Sci-Fi', 'collection:feature_films AND subject:(sci-fi OR "science fiction")'),
    ('Film Noir', 'collection:feature_films AND subject:"film noir"'),
    ('Mystery', 'collection:feature_films AND subject:mystery'),
    ('Adventure', 'collection:feature_films AND subject:adventure'),
    ('Drama', 'collection:feature_films AND subject:drama'),
    ('Thriller', 'collection:feature_films AND subject:thriller'),
    ('War', 'collection:feature_films AND subject:war'),
    ('Family', 'collection:feature_films AND subject:family'),
    ('Christmas', 'collection:feature_films AND subject:christmas'),
    ('Serials', 'collection:feature_films AND subject:serial'),
    ('Documentaries', 'subject:documentary'),
    ('Newsreels (Universal)', 'collection:universal_newsreels'),
    ('US Government Films', 'collection:FedFlix'),
    ('Movies of the 1920s', 'collection:feature_films AND year:[1920 TO 1929]'),
    ('Movies of the 1930s', 'collection:feature_films AND year:[1930 TO 1939]'),
    ('Movies of the 1940s', 'collection:feature_films AND year:[1940 TO 1949]'),
    ('Movies of the 1950s', 'collection:feature_films AND year:[1950 TO 1959]'),
    ('Movies of the 1960s', 'collection:feature_films AND year:[1960 TO 1969]'),
    ('Cartoons', 'collection:animationandcartoons'),
    ('Classic TV', 'collection:classic_tv'),
    ('Silent Films', 'collection:silent_films'),
    ('Vintage Footage (Prelinger)', 'collection:prelinger'),
]


# US government material, often posted without a licence tag
GOV = ('collection:universal_newsreels', 'collection:FedFlix')


def get(url):
    with urlopen(Request(url, headers={'User-Agent': 'DarealistFreeTV/1.0'}), timeout=30) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def text(v):
    return ' '.join(map(str, v)) if isinstance(v, list) else str(v or '')


def fav_path():
    folder = xbmcvfs.translatePath(xbmcaddon.Addon().getAddonInfo('profile'))
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, 'favorites.json')


def favorites():
    try:
        with open(fav_path(), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def folder(label, params):
    xbmcplugin.addDirectoryItem(HANDLE, BASE + '?' + urlencode(params), xbmcgui.ListItem(label), True)


def video(ident, title, plot='', faved=False):
    art = 'https://archive.org/services/img/' + ident
    item = xbmcgui.ListItem(title)
    item.setArt({'thumb': art, 'poster': art})
    info = item.getVideoInfoTag()
    info.setTitle(title)
    info.setPlot(plot)
    item.setProperty('IsPlayable', 'true')
    action = {'a': 'unfav' if faved else 'fav', 'id': ident, 'title': title}
    item.addContextMenuItems([('Remove from favorites' if faved else 'Add to favorites',
                               'RunPlugin(%s?%s)' % (BASE, urlencode(action)))])
    xbmcplugin.addDirectoryItem(HANDLE, BASE + '?' + urlencode({'a': 'play', 'id': ident}), item, False)


def listing(query, page):
    params = [('q', '%s AND %s' % (query, 'mediatype:movies' if query in GOV else FREE)), ('rows', ROWS), ('page', page), ('output', 'json'),
              ('sort[]', 'downloads desc')]
    params += [('fl[]', f) for f in ('identifier', 'title', 'year', 'description')]
    res = get('https://archive.org/advancedsearch.php?' + urlencode(params))['response']
    xbmcplugin.setContent(HANDLE, 'movies')
    for d in res['docs']:
        title = text(d.get('title')) or d['identifier']
        if d.get('year'):
            title += ' (%s)' % text(d['year'])
        video(d['identifier'], title, text(d.get('description'))[:600])
    if page * ROWS < res['numFound']:
        folder('[Next page]', {'a': 'list', 'q': query, 'p': page + 1})


def play(ident):
    files = get('https://archive.org/metadata/' + quote(ident))['files']
    mp4 = [f for f in files if f['name'].lower().endswith('.mp4')]
    if not mp4:
        xbmcgui.Dialog().ok('DAREALIST ARCHIVE TV', 'This title has no playable video. Try another.')
        return xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
    # the h.264 copy streams most reliably; otherwise take the largest
    best = max(mp4, key=lambda f: ('h.264' in f.get('format', '').lower(), int(f.get('size') or 0)))
    url = 'https://archive.org/download/%s/%s' % (quote(ident), quote(best['name']))
    xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=url))


def services():
    """Add a tile for each installed free TV add-on; selecting it opens that add-on."""
    query = {'jsonrpc': '2.0', 'id': 1, 'method': 'Addons.GetAddons',
             'params': {'type': 'xbmc.python.pluginsource', 'enabled': True, 'properties': ['name', 'thumbnail']}}
    found = json.loads(xbmc.executeJSONRPC(json.dumps(query))).get('result', {}).get('addons') or []
    for a in found:
        if re.search(r'pluto|tubi|local ?now', a['name'] + ' ' + a['addonid'], re.I):
            item = xbmcgui.ListItem(a['name'])
            item.setArt({'thumb': a.get('thumbnail', ''), 'icon': a.get('thumbnail', '')})
            xbmcplugin.addDirectoryItem(HANDLE, 'plugin://%s/' % a['addonid'], item, True)


BLENDER = [
    ('Big Buck Bunny', 'https://archive.org/download/BigBuckBunny_124/Content/big_buck_bunny_720p_surround.mp4'),
    ('Sintel', 'https://download.blender.org/durian/movies/Sintel.2010.1080p.mkv'),
    ('Tears of Steel', 'https://download.blender.org/demo/movies/ToS/tears_of_steel_720p.mov'),
]
NASA = [('Launches', 'rocket launch'), ('Moon', 'moon'), ('Mars', 'mars'), ('Space Station', 'space station'),
        ('Webb Telescope', 'webb telescope'),
        ('Apollo', 'apollo'), ('Hubble', 'hubble'), ('Artemis', 'artemis'), ('Earth From Space', 'earth from space'),
        ('Sun and Planets', 'solar system')]


def clip(title, params, art='', plot=''):
    item = xbmcgui.ListItem(title)
    if art:
        item.setArt({'thumb': art, 'poster': art})
    info = item.getVideoInfoTag()
    info.setTitle(title)
    info.setPlot(plot)
    item.setProperty('IsPlayable', 'true')
    xbmcplugin.addDirectoryItem(HANDLE, BASE + '?' + urlencode(params), item, False)


def secure(url):
    return quote(url.replace('http://', 'https://', 1), safe=':/~%')


def nasa_list(q, page):
    res = get('https://images-api.nasa.gov/search?' + urlencode({'q': q, 'media_type': 'video', 'page': page, 'page_size': ROWS}))['collection']
    for x in res.get('items', []):
        d = x['data'][0]
        art = secure(x['links'][0]['href']) if x.get('links') else ''
        clip(d.get('title', d['nasa_id']), {'a': 'nasaplay', 'id': d['nasa_id']}, art,
             'Source: NASA. ' + d.get('description', '')[:600])
    if page * ROWS < res.get('metadata', {}).get('total_hits', 0):
        folder('[Next page]', {'a': 'nasalist', 'q': q, 'p': page + 1})


def nasa_play(ident):
    res = get('https://images-api.nasa.gov/asset/' + quote(ident))['collection']
    urls = [i['href'] for i in res['items'] if i['href'].lower().endswith('.mp4')]
    # medium size streams well; fall back to whatever exists
    for tag in ('~medium', '~large', '~orig', ''):
        for u in urls:
            if tag in u:
                return xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=secure(u)))
    xbmcgui.Dialog().ok('DAREALIST ARCHIVE TV', 'This title has no playable video. Try another.')
    xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())


def channels(i):
    """Live channels of one free list: (name, logo, group, url)."""
    req = Request(free_lists.LISTS[int(i)][1], headers={'User-Agent': 'VLC/3.0'})
    with urlopen(req, timeout=30) as r:
        lines = r.read().decode('utf-8', 'replace').splitlines()
    info = None
    for line in lines:
        line = line.strip()
        if line.startswith('#EXTINF'):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', line))
            name = re.sub(r'[\w-]+="[^"]*"', '', line).split(',', 1)[-1].strip()
            info = (name or 'Channel', attrs.get('tvg-logo', ''), attrs.get('group-title') or 'Other')
        elif line and not line.startswith('#') and info:
            yield info + (line,)
            info = None


def live(p):
    if 'i' not in p:
        for i, name in free_lists.shown():
            item = xbmcgui.ListItem(name)
            item.addContextMenuItems([('Remove this list', 'RunPlugin(%s?a=freedel&i=%d)' % (BASE, i))])
            xbmcplugin.addDirectoryItem(HANDLE, BASE + '?' + urlencode({'a': 'live', 'i': i}), item, True)
        xbmcplugin.addDirectoryItem(HANDLE, BASE + '?a=freepick', xbmcgui.ListItem('Remove or bring back lists'), False)
        return
    if 'g' not in p and 's' not in p:
        folder('[Search]', {'a': 'live', 'i': p['i'], 's': '1'})
        for g in dict.fromkeys(c[2] for c in channels(p['i'])):
            folder(g, {'a': 'live', 'i': p['i'], 'g': g})
        return
    words = xbmcgui.Dialog().input('Search').strip().lower() if 's' in p else ''
    if 's' in p and not words:
        return
    for name, logo, group, url in channels(p['i']):
        if words in name.lower() if words else group == p['g']:
            clip(name, {'a': 'channel', 'u': url}, logo)


def main():
    p = dict(parse_qsl(sys.argv[2][1:]))
    a = p.get('a')
    if a == 'play':
        return play(p['id'])
    if a == 'channel':
        return xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=p['u']))
    if a in ('freedel', 'freepick'):
        if free_lists.remove(p['i']) if a == 'freedel' else free_lists.choose():
            xbmc.executebuiltin('Container.Refresh')
        return
    if a == 'nasaplay':
        return nasa_play(p['id'])
    if a == 'direct':
        url = dict(BLENDER)[p['id']]
        return xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=url))
    if a in ('fav', 'unfav'):
        favs = favorites()
        if a == 'fav':
            favs[p['id']] = p['title']
        else:
            favs.pop(p['id'], None)
        with open(fav_path(), 'w', encoding='utf-8') as f:
            json.dump(favs, f)
        return xbmc.executebuiltin('Container.Refresh')
    if a == 'list':
        listing(p['q'], int(p.get('p', 1)))
    elif a == 'search':
        words = ''.join(c for c in xbmcgui.Dialog().input('Search') if c.isalnum() or c == ' ').strip()
        if words:
            listing('title:(%s)' % words.lower(), 1)
    elif a == 'live':
        live(p)
    elif a == 'nasa':
        for label, q in NASA:
            folder(label, {'a': 'nasalist', 'q': q})
    elif a == 'nasalist':
        nasa_list(p['q'], int(p.get('p', 1)))
    elif a == 'blender':
        for title, _ in BLENDER:
            clip(title, {'a': 'direct', 'id': title}, plot='(c) Blender Foundation, Creative Commons Attribution.')
    elif a == 'favs':
        for ident, title in favorites().items():
            video(ident, title, faved=True)
    else:
        services()
        folder('Free Live Channels', {'a': 'live'})
        folder('[Search]', {'a': 'search'})
        folder('[Favorites]', {'a': 'favs'})
        for label, query in MENU:
            folder(label, {'a': 'list', 'q': query})
        folder('NASA', {'a': 'nasa'})
        folder('Blender Open Movies', {'a': 'blender'})
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=False)


try:
    main()
except Exception as e:
    xbmc.log('DAREALIST ARCHIVE TV: %r' % e, xbmc.LOGERROR)
    xbmcgui.Dialog().ok('DAREALIST ARCHIVE TV', 'Could not load that content. Check your connection and try again.')
    if any(x in sys.argv[2] for x in ('a=play', 'a=nasaplay', 'a=direct', 'a=channel')):
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
    else:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
