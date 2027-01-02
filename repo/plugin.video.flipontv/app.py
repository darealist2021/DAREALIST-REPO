"""FLIPON TV as one screen, the same as in the Android app: menu on the left, guide, preview, and full screen."""
import base64
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON = xbmcaddon.Addon('plugin.video.flipontv')
PATH = xbmcvfs.translatePath(ADDON.getAddonInfo('path'))
if PATH not in sys.path:
    sys.path.insert(0, PATH)

from sources import AGENT, KINDS, SHOWN, Say, Store, kind, plex  # noqa: E402

NAME, APP = 'FLIPON TV', 'com.darealist.flipon'
ICON = os.path.join(PATH, 'resources', 'icon.png')
MEDIA = os.path.join(PATH, 'resources', 'skins', 'Default', 'media')
WHITE, DOT = os.path.join(MEDIA, 'white.png'), os.path.join(MEDIA, 'dot.png')
BASE, PANEL, LINE, UNLIT, SOFT, LIT, TEXT, BLACK = '0xFF000000', '0xFF17130A', '0xFF3F3416', '0xFF2B2410', '0xFFB8AC8C', '0xFFFFD45E', '0xFFF8F2E2', '0xFF000000'
SPAN, ROWS, CELLS, GROUPS = 7200, 5, 7, 9
GX, GY, RH, CX, CW = 420, 412, 132, 852, 1068  # where the guide is
LEFT, RIGHT, UP, DOWN, PGUP, PGDN, OK, BACKS, MENU, CHUP, CHDN, STOP, INFO = 1, 2, 3, 4, 5, 6, 7, (9, 10, 92), 117, 184, 185, 13, 11


def clock(t):
    f = re.sub(r':%S', '', xbmc.getRegion('time')).replace('%H%H', '%H').replace('%I%I', '%I')
    s = time.strftime(f, time.localtime(t))
    return s[1:] if s.startswith('0') and not s.startswith('00') else s


def headers(u):
    return u if '|' in u else u + '|User-Agent=' + urllib.parse.quote(AGENT)


class Thing:
    """A control that is only told what has changed, which keeps the guide quick."""

    def __init__(self, c):
        self.c, self.was = c, {}

    def set(self, what, *v):
        if self.was.get(what) != v:
            self.was[what] = v
            getattr(self.c, what)(*v)

    def text(self, t, color):
        # Kodi keeps a label's first color, so the color goes into the text
        self.set('setLabel', '[COLOR %s]%s[/COLOR]' % (color[2:], t) if t else '')

    def box(self, x, y, w, h):
        self.set('setWidth', int(w))
        self.set('setHeight', int(h))
        self.set('setPosition', int(x), int(y))

    def away(self):
        self.set('setPosition', -4000, 0)


class Player(xbmc.Player):
    def __init__(self, win):
        super().__init__()
        self.win = win

    def onAVStarted(self):
        self.win.started()

    def onPlayBackError(self):
        self.win.failed()

    def onPlayBackEnded(self):
        self.win.failed()


class Guide(xbmcgui.WindowXML):
    def __init__(self, *a):
        self.store = Store(os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo('profile')), 'lists'), ADDON.getSetting('country') or 'us',
                           lambda t: xbmc.log('[flipontv] ' + t, xbmc.LOGWARNING))
        self.lock, self.pool, self.alive, self.ready = threading.RLock(), None, True, False
        self.data, self.bad, self.loading = {}, {}, set()
        self.all, self.by, self.groups, self.list = [], {}, [], []
        self.state = self.store.read('state') or {}
        self.pick_, self.gi, self.topg, self.row, self.top = self.state.get('list') or 'all', 1, 0, 0, 0
        self.zone, self.full, self.t0, self.cur = 'grid', False, 0, 0
        self.playing, self.playok, self.turn, self.bartime, self.saytime = None, False, 0, 0, 0
        self.multi, self.need = [], 0
        self.player = Player(self)

    # ---- the screen

    def onInit(self):
        if self.ready:
            return
        g, f, both = 'String.IsEqual(Window.Property(mode),guide)', 'String.IsEqual(Window.Property(bar),1)', ''
        new = []

        def image(x, y, w, h, color='', when=g, ratio=0, file=WHITE):
            c = xbmcgui.ControlImage(x, y, w, h, file, ratio, color) if color else xbmcgui.ControlImage(x, y, w, h, file, ratio)
            new.append((c, when))
            return Thing(c)

        def label(x, y, w, h, font, color=TEXT, when=g, align=4):
            c = xbmcgui.ControlLabel(x, y, w, h, '', font, color, alignment=align)
            new.append((c, when))
            return Thing(c)

        self.title, self.when = label(60, 36, 1200, 66, 'font45'), label(60, 104, 1200, 40, 'font13', LIT)
        about = xbmcgui.ControlTextBox(60, 150, 1200, 150, 'font13', SOFT)
        new.append((about, g))
        self.about = Thing(about)
        self.gbox = [image(40, 364 + 74 * i, 360, 74, PANEL) for i in range(GROUPS)]
        self.gname = [label(64, 364 + 74 * i, 250, 74, 'font13', SOFT) for i in range(GROUPS)]
        self.gnum = [label(300, 364 + 74 * i, 84, 74, 'font12', SOFT, align=5) for i in range(GROUPS)]
        self.times = [label(CX + CW * i // 4 + 4, 352, 250, 50, 'font13', SOFT) for i in range(4)]
        self.dot = image(CX, 396, 14, 14, '0xFFFF5D5D', file=DOT)
        self.rbox = [image(GX, GY + RH * i, 424, 124, PANEL) for i in range(ROWS)]
        self.logo = [image(GX + 10, GY + RH * i + 8, 172, 108, ratio=2, file='') for i in range(ROWS)]
        self.cname = [label(GX + 196, GY + RH * i, 220, 124, 'font12') for i in range(ROWS)]
        self.cells = [[(image(-4000, 0, 10, 124, PANEL), label(-4000, 0, 10, 40, 'font13'), label(-4000, 0, 10, 36, 'font12', SOFT)) for _ in range(CELLS)] for _ in range(ROWS)]
        self.none = label(GX + 20, GY + 60, 1300, 120, 'font13', SOFT)
        self.bback, self.blogo = image(60, 850, 1800, 180, '0xF017130A', f), image(90, 870, 220, 140, '', f, 2, '')
        self.bname, self.bsrc = label(340, 868, 430, 90, 'font37', LIT, f), label(340, 960, 420, 40, 'font12', SOFT, f)
        self.bshow, self.bnext = label(790, 868, 1040, 56, 'font37', TEXT, f), label(790, 958, 1040, 40, 'font13', SOFT, f)
        self.bline, self.bdone = image(790, 936, 1040, 7, LINE, f), image(790, 936, 10, 7, LIT, f)
        s = 'String.IsEqual(Window.Property(say),1)'
        self.sbox, self.stext = image(60, 292, 1230, 54, '0xFFFFD45E', s), label(80, 292, 1190, 54, 'font13', BLACK, s, 6)
        self.addControls([c for c, _ in new])
        for c, when in new:
            c.setVisibleCondition(when)
        self.ready = True
        self.mode(False)
        self.build()
        self.pool = ThreadPoolExecutor(4)
        for k, _ in self.sources():
            self.fetch(k)
        threading.Thread(target=self.tick, daemon=True).start()

    def mode(self, full):
        self.full = full
        self.setProperty('mode', 'full' if full else 'guide')
        if not full:
            self.bar(False)

    def say(self, text, wait=4):
        self.stext.set('setLabel', text)
        self.setProperty('say', '1' if text else '')
        self.saytime = time.time() + wait

    def bar(self, on):
        c = self.playing
        if on and c:
            now, l = time.time(), c.get('e') or []
            i = next((k for k, x in enumerate(l) if x[0] <= now < x[1]), -1)
            self.blogo.set('setImage', c.get('l') or ICON)
            self.bname.set('setLabel', '%d  %s' % (c['no'], c['n']))
            self.bsrc.set('setLabel', self.source(c['s']))
            self.bshow.set('setLabel', l[i][2] or c['n'] if i >= 0 else 'Live')
            x = l[i] if i >= 0 else [now, now + 1, '']
            self.bdone.box(790, 936, max(6, 1040 * (now - x[0]) / max(1, x[1] - x[0])), 7)
            n = '%s to %s. ' % (clock(x[0]), clock(x[1])) + ('Next: ' + l[i + 1][2] if i + 1 < len(l) else '') if i >= 0 else ''
            self.bnext.set('setLabel', n or 'OK opens the guide. Hold OK for options.')
            self.bartime = time.time() + 5
        self.setProperty('bar', '1' if on and c else '')

    def tick(self):
        m, n = xbmc.Monitor(), 0
        while self.alive and not m.waitForAbort(.5):
            n += 1
            now = time.time()
            if self.saytime and now > self.saytime and not self.need:
                self.saytime = 0
                self.setProperty('say', '')
            if self.bartime and now > self.bartime:
                self.bartime = 0
                self.bar(False)
            if n % 60 == 0 and not self.full:
                self.draw()

    # ---- channels

    def mine(self):
        return self.store.read('mine') or []

    def sources(self):
        return [(x['k'], x['n']) for x in self.mine()] + self.store.services()

    def source(self, k):
        return dict(self.sources()).get(k, '')

    def fetch(self, k, fresh=False):
        self.loading.add(k)

        def work():
            if not self.alive:
                return
            try:
                own = next((x for x in self.mine() if x['k'] == k), None)
                l = self.store.own(own, fresh) if own else self.store.load(k, fresh)
                self.bad.pop(k, None)
            except Say as e:
                l = None
                self.bad[k] = str(e)
            with self.lock:
                self.loading.discard(k)
                if l is not None:
                    self.data[k] = l
                if self.alive:
                    self.build()
                    if k == (self.state.get('last') or '').split('/')[0] and not self.playing and l:
                        c = self.by.get(self.state['last'])
                        if c in self.list:
                            self.row = self.list.index(c)
                            self.draw()
        self.pool.submit(work)

    def build(self):
        with self.lock:
            own = [x['k'] for x in self.mine()]
            order = [k for k, _ in self.sources()]
            got = [self.data[k] for k in order if k in self.data]
            for l in got:
                self.store.borrow(l, got)
            self.all, self.by, n, count = [], {}, 0, {}
            for l in got:
                for c in l:
                    n += 1
                    c['no'] = n
                    c['k'] = None if c['s'] in own else c.get('k') or kind(c)
                    self.all.append(c)
                    self.by['%s/%s' % (c['s'], c['i'])] = c
                    count[c['k']] = count.get(c['k'], 0) + 1
            f = self.state.get('favs') or []
            g = [('fav', 'Favorites', len([x for x in f if x in self.by])), ('all', 'All channels', len(self.all)), ('multi', 'Multiview', ''), ('multi2', '    2 screens', ''), ('multi3', '    3 screens', ''),
                 ('multi4', '    4 screens', ''), ('add', 'Add my channels', '')]
            g += [('src:' + k, t, len(self.data.get(k) or []) or ('...' if k in self.loading else '!')) for k, t in self.sources() if k in own]
            names = {k: t for k, t, _ in KINDS}
            g += [('kind:' + k, names[k], count[k]) for k in SHOWN if count.get(k)]
            g += [('src:' + k, t, len(self.data.get(k) or []) or ('...' if k in self.loading else '!')) for k, t in self.store.services()]
            self.groups = g + [('set', 'Settings', '')]
            at = self.list[self.row] if self.row < len(self.list) else None
            self.choose(self.pick_, at)
            self.draw()

    def choose(self, k, keep=None):
        self.pick_ = k
        if k == 'fav':
            self.list = [self.by[x] for x in self.state.get('favs') or [] if x in self.by]
        elif k.startswith('src:'):
            self.list = [c for c in self.all if c['s'] == k[4:]]
        elif k.startswith('kind:'):
            self.list = [c for c in self.all if c['k'] == k[5:]]
        else:
            self.list = self.all
        i = next((i for i, c in enumerate(self.list) if keep and c['s'] == keep['s'] and c['i'] == keep['i']), None)
        self.row = i if i is not None else min(self.row, max(0, len(self.list) - 1)) if keep else 0

    @staticmethod
    def at(c, t):
        return next((k for k, x in enumerate(c.get('e') or []) if x[0] <= t < x[1]), -1)

    def draw(self):
        if not self.ready or not self.alive or self.full:
            return
        with self.lock:
            now = time.time()
            base = int(now // 1800 * 1800)
            self.t0 = max(self.t0, base)
            self.cur = min(max(self.cur or now, self.t0, now if self.t0 == base else 0), self.t0 + SPAN - 1)
            g, gl = self.zone == 'groups', self.groups
            if not g:
                self.gi = next((i for i, x in enumerate(gl) if x[0] == self.pick_), 1)
            self.topg = max(0, min(max(min(self.topg, self.gi), self.gi - GROUPS + 1), len(gl) - GROUPS))
            for i in range(GROUPS):
                x = gl[self.topg + i] if self.topg + i < len(gl) else ('', '', '')
                sel = g and self.topg + i == self.gi
                self.gbox[i].set('setColorDiffuse', LIT if sel else LINE if x[0] == self.pick_ else BASE)
                self.gname[i].text(x[1], BLACK if sel else TEXT if x[0] == self.pick_ else SOFT)
                self.gnum[i].text(str(x[2]), BLACK if sel else SOFT)
            for i in range(4):
                self.times[i].set('setLabel', clock(self.t0 + 1800 * i))
            if self.t0 <= now < self.t0 + SPAN:
                self.dot.set('setPosition', int(CX + CW * (now - self.t0) / SPAN - 7), 394)
            else:
                self.dot.away()
            self.top = max(0, min(max(min(self.top, self.row), self.row - ROWS + 1), len(self.list) - ROWS))
            for j in range(ROWS):
                c = self.list[self.top + j] if self.top + j < len(self.list) else None
                self.line(j, c, c is not None and self.top + j == self.row and not g)
            self.none.set('setLabel', '' if self.list else 'Getting channels...' if self.loading else 'No favorites yet. Hold OK on a channel to add it.' if self.pick_ == 'fav' else
                          self.bad.get(self.pick_[4:], 'No channels here.'))
            c = self.list[self.row] if not g and self.row < len(self.list) else self.playing
            i = self.at(c, self.cur if not g else now) if c else -1
            e = c['e'][i] if i >= 0 else None
            self.title.set('setLabel', (e and e[2] or c['n']) if c else NAME)
            self.when.set('setLabel', '     '.join(x for x in ('%s to %s' % (clock(e[0]), clock(e[1])) if e else '', c['n'] if e else '', self.source(c['s']), 'Guide from ' + c['b'] if e and c.get('b') else '') if x) if c else '')
            self.about.set('setText', (c.get('d') or '') if c else 'Free live TV channels in one place.')

    def line(self, j, c, on):
        y = GY + RH * j
        if not c:
            self.rbox[j].away()
            self.logo[j].away()
            self.cname[j].set('setLabel', '')
            for p in self.cells[j]:
                for x in p:
                    x.away()
            return
        self.rbox[j].set('setPosition', GX, y)
        self.rbox[j].set('setColorDiffuse', LINE if on else PANEL)
        self.logo[j].set('setPosition', GX + 10, y + 8)
        self.logo[j].set('setImage', c.get('l') or ICON)
        n = c['n'] if len(c['n']) < 14 else self.fold(c['n'])
        if c in self.multi:
            n = 'Screen %d[CR]' % (self.multi.index(c) + 1) + c['n'][:16]
        self.cname[j].text('%d  %s' % (c['no'], n) if c not in self.multi else n, LIT if c is self.playing or c in self.multi else TEXT)
        out, t, end = [], self.t0, self.t0 + SPAN
        for x in c.get('e') or []:
            if x[1] <= t or x[0] >= end:
                continue
            if x[0] > t + 60:
                out.append((t, x[0], None))
            out.append((max(t, x[0]), min(end, x[1]), x))
            t = min(end, x[1])
        if t < end - 60:
            out.append((t, end, None))
        if len(out) > CELLS:
            out = out[:CELLS]
        now = time.time()
        for k, (b, a1, a2) in enumerate(self.cells[j]):
            if k >= len(out):
                b.away(), a1.away(), a2.away()
                continue
            a, z, x = out[k]
            left, wide = CX + CW * (a - self.t0) / SPAN, max(4, CW * (z - a) / SPAN - 6)
            sel = on and a <= self.cur < z
            b.box(left, y, wide, 124)
            b.set('setColorDiffuse', LIT if sel else UNLIT if x and x[0] <= now < x[1] else PANEL)
            if wide < 60:
                a1.away(), a2.away()
                continue
            a1.box(left + 18, y + (22 if x else 40), wide - 30, 42)
            a1.text((x[2] or c['n']) if x else '' if c.get('e') else 'No guide for this channel', BLACK if sel else TEXT if x else SOFT)
            a2.box(left + 18, y + 66, wide - 30, 36)
            a2.text('%s to %s' % (clock(x[0]), clock(x[1])) if x else '', BLACK if sel else SOFT)

    @staticmethod
    def fold(n):
        w, lines = n.split(), ['']
        for x in w:
            if lines[-1] and len(lines[-1]) + len(x) > 15:
                lines.append('')
            lines[-1] = (lines[-1] + ' ' + x).strip()
        return '[CR]'.join(lines[:3])

    # ---- watching

    def address(self, c):
        u = c['u']
        if u.startswith('plex:'):
            try:
                return plex(u[5:])
            except (OSError, ValueError, KeyError):
                raise Say('Plex did not answer. Try again in a moment.')
        return u

    def watch(self, c):
        self.turn += 1
        me = self.turn
        self.playing, self.playok = c, False
        self.state['last'] = '%s/%s' % (c['s'], c['i'])
        self.save()
        self.say('Loading %s...' % c['n'], 40)

        def work():
            try:
                u = self.address(c)
            except Say as e:
                if me == self.turn:
                    self.say(str(e), 6)
                return
            if me != self.turn or not self.alive:
                return
            i = xbmcgui.ListItem(c['n'], path=headers(u))
            i.setArt({'icon': c.get('l') or ICON, 'thumb': c.get('l') or ICON})
            i.setContentLookup(False)
            if not re.search(r'\.(ts|mp4|mkv)$', u.split('?')[0].split('|')[0]) and not c.get('raw'):
                i.setMimeType('application/vnd.apple.mpegurl')
                if ADDON.getSetting('adaptive') == 'true' and xbmc.getCondVisibility('System.HasAddon(inputstream.adaptive)'):
                    i.setPath(u.partition('|')[0])
                    i.setProperty('inputstream', 'inputstream.adaptive')
                    i.setProperty('inputstream.adaptive.manifest_type', 'hls')
                    i.setProperty('inputstream.adaptive.stream_headers', 'User-Agent=' + urllib.parse.quote(AGENT))
            self.player.play(i.getPath(), i, True)
        threading.Thread(target=work, daemon=True).start()

    def started(self):
        self.playok = True
        self.setProperty('say', '')
        self.saytime = 0
        if self.full:
            self.bar(True)

    def failed(self):
        if self.playing and self.alive:
            self.say('%s is not playing right now. Try another channel.' % self.playing['n'], 7)

    def open(self, c):
        if c is not self.playing or not self.playok:
            self.watch(c)
        self.mode(True)
        self.bar(True)

    def zap(self, d):
        l = self.list if self.playing in self.list else self.all
        if l and self.playing:
            self.watch(l[(l.index(self.playing) + d) % len(l)])
            self.bar(True)

    def save(self):
        self.state['list'] = self.pick_
        self.store.write('state', self.state)

    # ---- multiview: pick the channels one after another, and it starts by itself

    def begin(self, n, first=None):
        self.need, self.multi = n, [first] if first else []
        self.zone = 'grid'
        if self.full:
            self.mode(False)
        if first and first in self.list:
            self.row = min(len(self.list) - 1, self.list.index(first) + 1)
        self.ask()
        self.draw()

    def ask(self):
        k = len(self.multi) + 1
        self.say('Screen %d of %d: pick a channel and press OK. Back to cancel.' % (k, self.need), 1e9)

    def add(self, c):
        if c in self.multi:
            self.say('%s is already picked. Choose another one.' % c['n'], 1e9)
            return
        self.multi.append(c)
        if len(self.multi) < self.need:
            self.row = min(len(self.list) - 1, self.row + 1)
            self.ask()
            return
        l, self.need, self.multi = self.multi, 0, []
        self.state['multi'] = ['%s/%s' % (c['s'], c['i']) for c in l]
        self.save()
        self.launch(l)

    def launch(self, l):
        if not xbmc.getCondVisibility('System.Platform.Android'):
            self.say('Multiview needs an Android box, such as onn, Fire TV or Shield.', 7)
            return
        try:
            a = xbmcvfs.listdir('androidapp://sources/apps/')
            a = list(a[0]) + list(a[1])
        except Exception:
            a = []
        if a and not any(APP in x for x in a):
            self.say('Multiview needs the FLIPON TV app on this box. Install it first.', 8)
            return
        self.say('Starting multiview...', 6)

        def work():
            out = []
            for c in l:
                try:
                    u, _, h = self.address(c).partition('|')
                except Say:
                    continue
                h = dict(urllib.parse.parse_qsl(h))
                out.append({'n': c['n'], 'u': u, 'ua': h.get('User-Agent', AGENT)})
            self.turn += 1
            if self.player.isPlaying():
                self.player.stop()
                xbmc.sleep(600)
            self.playing = None
            d = base64.urlsafe_b64encode(json.dumps(out, separators=(',', ':')).encode('utf-8')).decode('ascii').rstrip('=')
            xbmc.executebuiltin('StartAndroidActivity("%s","android.intent.action.VIEW","video/*","flipon://multi?d=%s")' % (APP, d))
            self.draw()
        threading.Thread(target=work, daemon=True).start()

    def multimenu(self):
        last = [self.by[x] for x in self.state.get('multi') or [] if x in self.by]
        rows = ([('Same as last time: ' + ', '.join(c['n'] for c in last), 0)] if len(last) > 1 else []) + [('%d screens' % n, n) for n in (2, 3, 4)]
        i = xbmcgui.Dialog().select('Multiview', [r[0] for r in rows])
        if i >= 0:
            self.launch(last) if rows[i][1] == 0 else self.begin(rows[i][1])

    # ---- menus

    def channelmenu(self, c):
        key = '%s/%s' % (c['s'], c['i'])
        f = self.state.setdefault('favs', [])
        rows = ['Watch', 'Multiview with 2 screens', 'Multiview with 3 screens', 'Multiview with 4 screens', 'Remove from favorites' if key in f else 'Add to favorites', 'Get channels and guide again']
        i = xbmcgui.Dialog().select(c['n'], rows)
        if i == 0:
            self.open(c)
        elif 1 <= i <= 3:
            self.begin(i + 1, c)
        elif i == 4:
            f.remove(key) if key in f else f.append(key)
            self.save()
            self.build()
            self.say('Removed from favorites.' if key not in f else 'Added to favorites.')
        elif i == 5:
            self.fetch(c['s'], True)
            self.say('Getting %s again...' % self.source(c['s']))

    def addmenu(self):
        d, l = xbmcgui.Dialog(), self.mine()
        rows = ['M3U link', 'Xtream codes', 'Playlist file on this box or a USB drive'] + ['Remove: ' + x['n'] for x in l]
        i = d.select('Add my channels', rows)
        if i < 0:
            return
        if i > 2:
            if d.yesno(NAME, 'Remove %s?' % l[i - 3]['n']):
                self.data.pop(l[i - 3]['k'], None)
                del l[i - 3]
                self.store.write('mine', l)
                self.choose('all')
                self.build()
            return
        x = {'k': 'my%x' % int(time.time())}
        if i == 0:
            x['u'] = d.input('M3U link', 'http://').strip()
            if not re.match(r'(?i)https?://[^/]+\S', x['u']):
                return
        elif i == 1:
            h = d.input('Server address, for example http://server.com:8080', 'http://').strip().rstrip('/')
            if not re.match(r'(?i)https?://[^/]+\S', h):
                return
            x.update(host=h, user=d.input('User name').strip())
            x['pass'] = d.input('Password').strip() if x['user'] else ''
            if not x['pass']:
                return
        else:
            x['u'] = d.browse(1, 'Pick a playlist file', 'files', '.m3u|.m3u8|.txt')
            if not x['u'] or x['u'].endswith(('/', '\\')):
                return
        x['n'] = d.input('Name for it', 'My channels').strip() or 'My channels'
        self.store.write('mine', [x] + l)
        self.fetch(x['k'])
        self.choose('src:' + x['k'])
        self.zone = 'grid'
        self.build()
        self.say('Getting %s...' % x['n'], 5)

    def settings(self):
        d = xbmcgui.Dialog()
        i = d.select('Settings', ['Get all channels and guides again', 'Country and player', 'Plain list instead of this screen'])
        if i == 0:
            for k, _ in self.sources():
                self.fetch(k, True)
            self.say('Getting everything again...')
        elif i == 1:
            c = self.store.country
            ADDON.openSettings()
            n = xbmcaddon.Addon('plugin.video.flipontv').getSetting('country') or 'us'
            if n != c:
                self.store.country = n
                self.store.held, self.data = {}, {}
                for k, _ in self.sources():
                    self.fetch(k)
        elif i == 2:
            self.leave()
            xbmc.executebuiltin('ActivateWindow(Videos,plugin://plugin.video.flipontv/?a=menu,return)')

    def enter(self):
        k = self.groups[self.gi][0]
        if k == 'multi':
            self.multimenu()
        elif k.startswith('multi'):
            self.begin(int(k[5:]))
        elif k == 'add':
            self.addmenu()
        elif k == 'set':
            self.settings()
        else:
            self.choose(k)
            self.top = 0
            self.zone = 'grid' if self.list else 'groups'
            self.t0 = self.cur = 0
            self.save()
        self.draw()

    # ---- the remote

    def onAction(self, action):
        a = action.getId()
        if not self.ready or a in (0, 107):
            return
        try:
            if self.full:
                self.keyfull(a)
            else:
                self.keyguide(a)
        except Exception as e:  # one bad key press must not close the screen
            xbmc.log('[flipontv] key %d: %r' % (a, e), xbmc.LOGERROR)

    def keyfull(self, a):
        if a in BACKS or a in (OK, LEFT, RIGHT):
            self.mode(False)
            if self.playing in self.list:
                self.row = self.list.index(self.playing)
            self.zone = 'grid'
            self.t0 = self.cur = 0
            self.draw()
        elif a in (UP, CHUP, PGUP):
            self.zap(1 if a != UP else -1) if a != PGUP else self.zap(1)
        elif a in (DOWN, CHDN, PGDN):
            self.zap(-1) if a != DOWN else self.zap(1)
        elif a == MENU and self.playing:
            self.channelmenu(self.playing)
        elif a == INFO:
            self.bar(True)
        elif a == STOP:
            self.player.stop()
            self.mode(False)
            self.draw()

    def keyguide(self, a):
        n, g = len(self.list), self.zone == 'groups'
        if a in BACKS:
            if self.need:
                self.need, self.multi = 0, []
                self.say('Multiview is cancelled.')
            elif g and n:
                self.zone = 'grid'
            else:
                self.leave()
                return
        elif a == OK:
            if g:
                self.enter()
            elif n:
                c = self.list[self.row]
                self.add(c) if self.need else self.open(c)
        elif a == MENU:
            if not g and n:
                self.channelmenu(self.list[self.row])
            elif g:
                self.enter()
        elif a in (UP, DOWN):
            d = 1 if a == DOWN else -1
            if g:
                self.gi = max(0, min(len(self.groups) - 1, self.gi + d))
            else:
                self.row = max(0, min(n - 1, self.row + d))
        elif a in (PGUP, PGDN, CHUP, CHDN):
            d = -ROWS if a in (PGUP, CHUP) else ROWS
            if g:
                self.gi = max(0, min(len(self.groups) - 1, self.gi + d))
            else:
                self.row = max(0, min(n - 1, self.row + d))
        elif a == LEFT and not g:
            i = self.at(self.list[self.row], self.cur) if n else -1
            e = self.list[self.row]['e'][i] if i >= 0 else None
            base = int(time.time() // 1800 * 1800)
            to = (e[0] if e else self.cur - self.cur % 1800) - 60
            if to < time.time():
                if self.cur > time.time() + 60:
                    self.cur = time.time()
                    self.t0 = base
                else:
                    self.zone = 'groups'
            else:
                self.cur = to
                while self.cur < self.t0:
                    self.t0 -= 1800
        elif a == RIGHT:
            if g:
                if n:
                    self.zone = 'grid'
            elif n:
                i = self.at(self.list[self.row], self.cur)
                e = self.list[self.row]['e'][i] if i >= 0 else None
                to = (e[1] if e else self.cur - self.cur % 1800 + 1800) + 1
                if to < time.time() + 22 * 3600:
                    self.cur = to
                    while self.cur >= self.t0 + SPAN - 900:
                        self.t0 += 1800
        elif a == STOP:
            self.player.stop()
            self.playing = None
        else:
            return
        self.draw()

    def leave(self):
        self.alive = False
        self.turn += 1
        if self.playing and self.player.isPlaying():
            self.player.stop()
        self.close()


def main():
    home = xbmcgui.Window(10000)
    if home.getProperty('flipontv'):
        return
    home.setProperty('flipontv', '1')
    w = Guide('guide.xml', PATH, 'Default', '1080i')
    try:
        w.doModal()
    finally:
        home.clearProperty('flipontv')
        w.alive = False
        if w.pool:
            w.pool.shutdown(wait=False)
        del w


main()
