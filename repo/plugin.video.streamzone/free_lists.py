"""Free channel lists shown under "Free channels". To add one: ('Name', 'link'),"""
_BUDDY = 'https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/'
_APS = 'https://www.apsattv.com/'
LISTS = [
    ('Pluto TV', _BUDDY + 'plutotv_us.m3u'),
    ('The Roku Channel', _BUDDY + 'roku_all.m3u'),
    ('Tubi TV', _BUDDY + 'tubi_all.m3u'),
    ('Plex TV', _BUDDY + 'plex_all.m3u'),
    ('Fire TV', _APS + 'firetv.m3u'),
    ('LG Channels', _APS + 'uslg.m3u'),
    ('Vizio WatchFree+', _APS + 'vizio.m3u'),
    ('Xumo', _APS + 'xumo.m3u'),
    ('Local Now', _APS + 'localnow.m3u'),
    ('Tablo', _APS + 'tablo.m3u'),
    ('Cineverse', _APS + 'cineverse.m3u'),
    ('Vidaa TV', _APS + 'vidaa.m3u'),
    ('HP TV', _APS + 'hp.m3u'),
    ('Whale TV+', _APS + 'whaletvplus_all.m3u'),
    ('TCL TV Plus', _APS + 'tclplus.m3u'),
    ('Xiaomi TV+', _APS + 'xiaomi.m3u'),
    ('Rakuten TV UK', _APS + 'rakutentv-uk.m3u'),
    ('Free-TV (worldwide)', 'https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8'),
    ('IPTV-org: United States', 'https://iptv-org.github.io/iptv/countries/us.m3u'),
    ('IPTV-org: English', 'https://iptv-org.github.io/iptv/languages/eng.m3u'),
    ('IPTV-org: Spanish', 'https://iptv-org.github.io/iptv/languages/spa.m3u'),
]


# ---------- removing lists ----------
def _file():
    import os, xbmcaddon, xbmcvfs
    return os.path.join(xbmcvfs.translatePath(xbmcaddon.Addon().getAddonInfo('profile')), 'removed_lists.json')


def removed():
    import json
    try:
        with open(_file(), encoding='utf-8') as f:
            return set(json.load(f))
    except (OSError, ValueError, TypeError):
        return set()


def _save(names):
    import json, os
    path = _file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(sorted(names), f)


def shown():
    """[(number, name)] of the lists that have not been removed."""
    gone = removed()
    return [(i, name) for i, (name, _) in enumerate(LISTS) if name not in gone]


def remove(i):
    """Asks, then removes one list. Returns True if it was removed."""
    import xbmcgui
    name = LISTS[int(i)][0]
    if not xbmcgui.Dialog().yesno('Remove list', 'Remove %s? You can bring it back later.' % name):
        return False
    _save(removed() | {name})
    return True


def choose():
    """Tick list: ticked lists are shown, the rest are removed. Returns True if saved."""
    import xbmcgui
    names, gone = [name for name, _ in LISTS], removed()
    picked = xbmcgui.Dialog().multiselect('Tick the lists to keep', names, preselect=[i for i, n in enumerate(names) if n not in gone])
    if picked is None:
        return False
    _save({n for i, n in enumerate(names) if i not in picked})
    return True
