"""FLIPON TV: free live channels, with what is on now and next."""
import os
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from sources import AGENT, KINDS, SHOWN, Say, Store, kind, plex

ADDON = xbmcaddon.Addon()
NAME = 'FLIPON TV'
BASE, HANDLE = sys.argv[0], int(sys.argv[1])
ARG = dict(urllib.parse.parse_qsl(sys.argv[2][1:]))
HOME = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
PICS = os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo('path')), 'resources')
ICON, FANART = os.path.join(PICS, 'icon.png'), os.path.join(PICS, 'fanart.jpg')
store = Store(os.path.join(HOME, 'lists'), ADDON.getSetting('country') or 'us', lambda t: xbmc.log('[flipontv] ' + t, xbmc.LOGWARNING))


def link(**k):
    return BASE + '?' + urllib.parse.urlencode(k)


def clock(t):
    s = time.strftime(xbmc.getRegion('time').replace(':%S', '').replace('%H%H', '%H').replace('%I%I', '%I'), time.localtime(t))
    return s.lstrip('0') if s[:2] != '00' else s


def info(item, title, plot='', channel=''):
    try:
        v = item.getVideoInfoTag()
        v.setMediaType('video')
        v.setTitle(title)
        v.setPlot(plot)
    except AttributeError:  # Kodi 19
        item.setInfo('video', {'title': title, 'plot': plot, 'mediatype': 'video'})


def folder(label, art='DefaultFolder.png', plot='', menu=None, is_folder=True, **k):
    i = xbmcgui.ListItem(label, offscreen=True)
    i.setArt({'icon': art, 'thumb': art, 'fanart': FANART})
    info(i, label, plot)
    if menu:
        i.addContextMenuItems(menu)
    xbmcplugin.addDirectoryItem(HANDLE, link(**k), i, is_folder)


def favorites():
    return store.read('favorites') or []


def key(c):
    return '%s/%s' % (c['s'], c['i'])


def channel(c, favs, more=False):
    now = time.time()
    shows = [x for x in c.get('e') or [] if x[1] > now]
    on = shows[0] if shows and shows[0][0] <= now else None
    label = '[B]%s[/B]' % c['n'] + ('  [COLOR gold]%s[/COLOR]' % on[2] if on and on[2] else '')
    plot = ''
    if on:
        plot = '[B]Now:[/B] %s (until %s)' % (on[2] or c['n'], clock(on[1]))
    for x in [x for x in shows if x[0] > now][:4]:
        plot += '\n%s  %s' % (clock(x[0]), x[2] or c['n'])
    plot += ('\n\n' if plot else '') + (c.get('d') or '') + ('\n' if c.get('d') else '') + store.name(c['s']) + ('. Guide from %s.' % c['b'] if c.get('b') else '')
    i = xbmcgui.ListItem(label, offscreen=True)
    i.setArt({'icon': c.get('l') or ICON, 'thumb': c.get('l') or ICON, 'fanart': FANART})
    info(i, label, plot)  # skins show the title, so what is on now has to be in it
    i.setProperty('IsPlayable', 'true')
    fav = key(c) in favs
    menu = [('Remove from FLIPON TV favorites' if fav else 'Add to FLIPON TV favorites', 'RunPlugin(%s)' % link(a='fav', c=key(c)))]
    if shows:
        menu.insert(0, ('What is on today', 'Container.Update(%s)' % link(a='day', c=key(c))))
    menu.append(('Get channels and guide again', 'RunPlugin(%s)' % link(a='again', s=c['s'])))
    i.addContextMenuItems(menu)
    xbmcplugin.addDirectoryItem(HANDLE, link(a='play', c=key(c)), i, False)


def everything(only=None):
    """All services at once. One that does not answer is left out."""
    want = [s[0] for s in store.services() if only is None or s[0] in only]
    slow = [k for k in want if store.age(store.file(k)) > 2 * 3600]
    bar = None
    if slow:
        bar = xbmcgui.DialogProgressBG()
        bar.create(NAME, 'Getting channels...')
    got, n = {}, 0
    try:
        with ThreadPoolExecutor(4) as pool:
            jobs = {pool.submit(store.load, k): k for k in want}
            for j in as_completed(jobs):
                n += 1
                try:
                    got[jobs[j]] = j.result()
                except Say:
                    pass
                if bar:
                    bar.update(100 * n // len(want), NAME, store.name(jobs[j]))
    finally:
        if bar:
            bar.close()
    l = [got[k] for k in want if k in got]
    for x in l:
        store.borrow(x, l)
    return l


def end(content='videos', keep=False):
    xbmcplugin.setContent(HANDLE, content)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=keep)


def sortable():
    for m in (xbmcplugin.SORT_METHOD_UNSORTED, xbmcplugin.SORT_METHOD_LABEL_IGNORE_THE):
        xbmcplugin.addSortMethod(HANDLE, m)


def root():
    f = favorites()
    if f:
        folder('Favorites', 'DefaultFavourites.png', a='favs')
    folder('All channels', ICON, 'Every channel of every service.', a='all')
    folder('Categories', 'DefaultGenre.png', 'News, sports, movies and more.', a='kinds')
    folder('Search', 'DefaultAddonsSearch.png', 'Looks in the names of channels and in what is on now.', a='search')
    for k, n in store.services():
        folder('[COLOR gold]%s[/COLOR]' % n, ICON, 'Live channels from %s.' % n, [('Get channels and guide again', 'RunPlugin(%s)' % link(a='again', s=k))], a='list', s=k)
    folder('Settings', 'DefaultAddonProgram.png', is_folder=False, a='settings')
    end('files')


def one(k):
    l = store.load(k)
    if sum(1 for c in l if c.get('e')) < len(l) / 2 and store.country == 'us':
        store.borrow(l, everything(('pluto', 'samsung', 'plex', 'lg', 'xumo')))
    f = set(favorites())
    sortable()
    for c in l:
        channel(c, f)
    end()


def show(l):
    f = set(favorites())
    sortable()
    for c in l:
        channel(c, f)
    end()


def kinds():
    n = {}
    for l in everything():
        for c in l:
            k = kind(c)
            n[k] = n.get(k, 0) + 1
    names = {k: t for k, t, _ in KINDS}
    for k in SHOWN:
        if n.get(k):
            folder('%s  [COLOR gray]%d[/COLOR]' % (names[k], n[k]), 'DefaultGenre.png', a='kind', k=k)
    end('files')


def search():
    q = ARG.get('q')
    if not q:
        q = xbmcgui.Dialog().input('Channel or show').strip()
        if not q:
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
            return
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        xbmc.executebuiltin('Container.Update(%s,replace)' % link(a='search', q=q))  # so that going back does not ask again
        return
    now, w = time.time(), q.lower()
    show([c for l in everything() for c in l if w in c['n'].lower() or any(w in (x[2] or '').lower() for x in (c.get('e') or []) if x[0] <= now < x[1])])


def find(k):
    s, _, i = k.partition('/')
    for c in store.load(s):
        if c['i'] == i:
            return c
    raise Say('This channel is not on %s anymore.' % store.name(s))


def day():
    c, now = find(ARG['c']), time.time()
    if not c.get('e'):
        store.borrow([c], everything(('pluto', 'samsung', 'plex', 'lg', 'xumo')))
    for x in c.get('e') or []:
        if x[1] > now:
            i = xbmcgui.ListItem('%s  %s%s' % (clock(x[0]), x[2] or c['n'], '  [COLOR gold]now[/COLOR]' if x[0] <= now else ''), offscreen=True)
            i.setArt({'icon': c.get('l') or ICON, 'thumb': c.get('l') or ICON, 'fanart': FANART})
            info(i, i.getLabel(), '%s, %s to %s' % (c['n'], clock(x[0]), clock(x[1])))
            i.setProperty('IsPlayable', 'true')
            xbmcplugin.addDirectoryItem(HANDLE, link(a='play', c=ARG['c']), i, False)
    end()


def play():
    c = find(ARG['c'])
    u = c['u']
    if u.startswith('plex:'):
        try:
            u = plex(u[5:])
        except (OSError, ValueError, KeyError):
            raise Say('Plex did not answer. Try again in a moment.')
    i = xbmcgui.ListItem(c['n'], path=u if '|' in u else u + '|User-Agent=' + urllib.parse.quote(AGENT))
    i.setArt({'icon': c.get('l') or ICON, 'thumb': c.get('l') or ICON})
    now = time.time()
    on = next((x[2] for x in c.get('e') or [] if x[0] <= now < x[1]), '')
    info(i, c['n'] + (': ' + on if on else ''), c.get('d') or '')
    i.setContentLookup(False)
    if '.ts' not in u.split('?')[0][-4:]:
        i.setMimeType('application/vnd.apple.mpegurl')
        if ADDON.getSetting('adaptive') == 'true' and xbmc.getCondVisibility('System.HasAddon(inputstream.adaptive)'):
            i.setPath(u.partition('|')[0])
            i.setProperty('inputstream', 'inputstream.adaptive')
            i.setProperty('inputstream.adaptive.manifest_type', 'hls')
            for p in ('manifest_headers', 'stream_headers'):
                i.setProperty('inputstream.adaptive.' + p, 'User-Agent=' + urllib.parse.quote(AGENT))
    xbmcplugin.setResolvedUrl(HANDLE, True, i)


def fav():
    f, k = favorites(), ARG['c']
    f = [x for x in f if x != k] if k in f else f + [k]
    store.write('favorites', f)
    xbmcgui.Dialog().notification(NAME, 'Added to favorites.' if k in f else 'Removed from favorites.', ICON, 2500)
    xbmc.executebuiltin('Container.Refresh')


def favs():
    l = []
    for k in favorites():
        try:
            l.append(find(k))
        except Say:
            pass
    show(l)


def again():
    store.load(ARG['s'], True)
    xbmcgui.Dialog().notification(NAME, store.name(ARG['s']) + ' is up to date.', ICON, 3000)
    xbmc.executebuiltin('Container.Refresh')


def main():
    a = ARG.get('a')
    try:
        if a == 'list':
            one(ARG['s'])
        elif a == 'all':
            show([c for l in everything() for c in l])
        elif a == 'kind':
            show([c for l in everything() for c in l if kind(c) == ARG['k']])
        elif a == 'settings':
            ADDON.openSettings()
        elif a is None and ADDON.getSetting('screen') != 'false' and xbmc.getCondVisibility('Window.IsVisible(videos) | Window.IsVisible(programs) | Window.IsVisible(addonbrowser)'):
            # opens the screen that looks like the app. Widgets and other add-ons still get the list
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
            xbmc.executebuiltin('RunScript(%s)' % os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo('path')), 'app.py'))
        else:
            {'kinds': kinds, 'search': search, 'day': day, 'play': play, 'fav': fav, 'favs': favs, 'again': again}.get(a, root)()
    except Say as e:
        xbmcgui.Dialog().notification(NAME, str(e), ICON, 5000)
        if a == 'play':
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        elif a not in ('fav', 'again'):
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)


main()
