"""Add a playlist from a phone: shows a QR code that opens a form served by this device."""
import html, os, re, secrets, socket, struct, time, zlib
from urllib.parse import parse_qs
import xbmc, xbmcaddon, xbmcgui, xbmcvfs

MINUTES = 10
TYPES = [('xtream', 'Xtream Codes'), ('m3u', 'M3U link'), ('stalker', 'Stalker portal')]
FIELDS = {'xtream': [('host', 'Server (http://host:port)'), ('user', 'Username'), ('pass', 'Password')],
          'm3u': [('url', 'M3U link')],
          'stalker': [('host', 'Portal URL'), ('mac', 'MAC address (00:1A:79:00:00:00)')]}


# ---------- QR code (version 3, level M, byte mode: up to 42 characters) ----------
def _gf(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = (a << 1) ^ (0x11D if a & 128 else 0)
        b >>= 1
    return r


def _ecc(data, n):
    gen, root = [1], 1
    for _ in range(n):
        gen = [a ^ _gf(b, root) for a, b in zip(gen + [0], [0] + gen)]
        root = _gf(root, 2)
    rem = list(data) + [0] * n
    for i in range(len(data)):
        f = rem[i]
        for j, g in enumerate(gen):
            rem[i + j] ^= _gf(g, f)
    return rem[-n:]


def qr_matrix(text):
    raw, size = text.encode('ascii'), 29
    if len(raw) > 42:
        raise ValueError('too long for this QR code')
    bits = '0100' + format(len(raw), '08b') + ''.join(format(b, '08b') for b in raw) + '0000'
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    data += [(0xEC, 0x11)[i % 2] for i in range(44 - len(data))]
    stream = ''.join(format(b, '08b') for b in data + _ecc(data, 26)) + '0' * 7
    grid = [[None] * size for _ in range(size)]
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= top + r < size and 0 <= left + c < size:
                    d = max(abs(r - 3), abs(c - 3))
                    grid[top + r][left + c] = int(d in (0, 1, 3))
    for r in range(-2, 3):
        for c in range(-2, 3):
            grid[22 + r][22 + c] = int(max(abs(r), abs(c)) != 1)
    for i in range(8, size - 8):
        grid[6][i] = grid[i][6] = int(i % 2 == 0)
    # format information for level M, mask 0
    rem = 0
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    fmt = rem ^ 0x5412
    bit = lambda i: (fmt >> i) & 1
    for i in range(15):
        r = i if i < 6 else i + 1 if i < 8 else size - 15 + i
        grid[r][8] = bit(i)
        c = size - 1 - i if i < 8 else 7 if i == 8 else 14 - i
        grid[8][c] = bit(i)
    grid[size - 8][8] = 1
    todo, up, right = iter(stream), True, size - 1
    while right > 0:
        if right == 6:
            right = 5
        for r in (range(size - 1, -1, -1) if up else range(size)):
            for c in (right, right - 1):
                if grid[r][c] is None:
                    grid[r][c] = int(next(todo)) ^ int((r + c) % 2 == 0)
        up, right = not up, right - 2
    return grid


def _png(path, rows):
    """rows: list of rows of (r, g, b) tuples."""
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b''.join(b'\0' + b''.join(bytes(p) for p in row) for row in rows)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', len(rows[0]), len(rows), 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def qr_png(path, text, scale=20, quiet=4):
    grid = qr_matrix(text)
    blank = [0] * (len(grid) + quiet * 2)
    full = [blank] * quiet + [[0] * quiet + row + [0] * quiet for row in grid] + [blank] * quiet
    rows = []
    for row in full:
        rows += [[(0, 0, 0) if v else (255, 255, 255) for v in row for _ in range(scale)]] * scale
    _png(path, rows)


# ---------- form ----------
def local_ip():
    found = [xbmc.getIPAddress()]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('192.0.2.1', 9))  # sends nothing; only picks the network in use
        found.append(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    found = [ip for ip in found if re.match(r'\d+\.\d+\.\d+\.\d+$', ip or '') and not ip.startswith(('127.', '0.', '169.254.'))]

    def rank(ip):  # home network addresses first, then anything else that is connected
        if ip.startswith('192.168.'):
            return 0
        return 1 if re.match(r'(10|172\.(1[6-9]|2\d|3[01]))\.', ip) else 2
    return min(found, key=rank) if found else ''


def tidy(form):
    """Returns (playlist, error)."""
    kind = form.get('type')
    if kind not in FIELDS:
        return None, 'Choose a playlist type.'
    v = {'type': kind, 'name': form.get('name', '')}
    for key, label in FIELDS[kind]:
        v[key] = form.get(kind + '_' + key, '')
        if not v[key]:
            return None, 'Fill in: ' + label.split(' (')[0]
    for key in ('host', 'url'):
        if key in v and '://' not in v[key]:
            v[key] = 'http://' + v[key]
    if 'host' in v:
        v['host'] = v['host'].rstrip('/')
    if 'mac' in v:
        v['mac'] = v['mac'].upper().replace('-', ':')
        if not re.match(r'([0-9A-F]{2}:){5}[0-9A-F]{2}$', v['mac']):
            return None, 'The MAC address should look like 00:1A:79:00:00:00'
    return v, ''


def page(title, form=None, error='', sent=False):
    head = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>%s</title>"
            '<style>body{font:17px sans-serif;background:#0b1426;color:#fff;padding:16px;max-width:520px;margin:auto}'
            'input,select,button{box-sizing:border-box;width:100%%;font:inherit;padding:12px;margin:6px 0}'
            '.e{background:#7a1f1f;padding:12px;border-radius:6px}</style><h2>%s</h2>') % ((html.escape(title),) * 2)
    if sent:
        return head + '<h3>Sent. Check your TV.</h3>'
    form = form or {}
    box = lambda name, label: ("<input name='%s' placeholder='%s' value='%s' autocomplete=off autocorrect=off autocapitalize=none spellcheck=false>"
                               % (name, html.escape(label), html.escape(form.get(name, ''))))
    out = head + ('<p class=e>%s</p>' % html.escape(error) if error else '') + '<form method=post autocomplete=off><select name=type id=t>'
    for kind, label in TYPES:
        out += '<option value=%s%s>%s</option>' % (kind, ' selected' if form.get('type') == kind else '', label)
    out += '</select>' + box('name', 'Playlist name (optional)')
    for kind, _ in TYPES:
        out += '<div data-t=%s>%s</div>' % (kind, ''.join(box(kind + '_' + k, label) for k, label in FIELDS[kind]))
    return out + ("<button>Send to TV</button></form><script>var t=document.getElementById('t');function f(){document.querySelectorAll('[data-t]')"
                  ".forEach(function(d){d.style.display=d.getAttribute('data-t')==t.value?'':'none'})}t.onchange=f;f()</script>")


class Server:
    """A tiny web server without threads: call step() often. Kodi can crash if a script uses threads."""

    def __init__(self, title, token, check):
        self.title, self.path, self.check = title, '/' + token, check
        self.result, self.clients = None, {}
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.sock.bind(('', 0))
            self.sock.listen(16)
            self.sock.setblocking(False)
        except OSError:
            self.sock.close()
            raise
        self.port = self.sock.getsockname()[1]

    def step(self):
        while len(self.clients) < 32:
            try:
                conn = self.sock.accept()[0]
            except OSError:
                break
            conn.setblocking(False)
            self.clients[conn] = [b'', time.time()]
        for conn, state in list(self.clients.items()):
            try:
                self.read(conn, state)
            except BlockingIOError:
                if time.time() - state[1] > 15:
                    self.drop(conn)
            except (OSError, ValueError):
                self.drop(conn)

    def drop(self, conn):
        self.clients.pop(conn, None)
        conn.close()

    def read(self, conn, state):
        while True:
            head, gap, body = state[0].partition(b'\r\n\r\n')
            if gap:
                size = re.search(rb'(?im)^content-length:[ \t]*(\d+)', head)
                size = int(size.group(1)) if size else 0
                if size > 16384 or len(body) >= size:
                    break
            if len(state[0]) > 65536:
                raise ValueError
            data = conn.recv(8192)
            if not data:
                raise ValueError
            state[0] += data
        method, path = (head.split(b'\r\n')[0].decode('latin-1').split(' ') + [''])[:2]
        text, code, value = 'Not found', '404 Not Found', None
        if path == self.path and method == 'GET':
            text, code = page(self.title), '200 OK'
        elif path == self.path and method == 'POST' and size <= 16384:
            raw = parse_qs(body[:size].decode('utf-8', 'replace'))
            form = {k: v[0].strip() for k, v in raw.items()}
            value, error = tidy(form)
            error = error or self.check(value)
            if error:
                value = None
            text, code = page(self.title, form, error, sent=not error), '200 OK'
        out = text.encode('utf-8')
        conn.settimeout(3)
        conn.sendall(('HTTP/1.1 %s\r\nContent-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n'
                      'Connection: close\r\nContent-Length: %d\r\n\r\n' % (code, len(out))).encode() + out)
        try:
            conn.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        self.drop(conn)
        self.result = self.result or value

    def close(self):
        for conn in list(self.clients):
            self.drop(conn)
        self.sock.close()


# ---------- TV screen ----------
class _Screen(xbmcgui.WindowDialog):
    cancelled = False

    def build(self, qr, dark, blue, gold, url, title):
        # Fixed numbers for a 1280x720 layout: they stay on screen even if a device reports its size wrongly.
        self.addControl(xbmcgui.ControlImage(20, 280, 880, 420, dark))
        self.addControl(xbmcgui.ControlImage(30, 290, 400, 400, qr))
        for top, text in ((295, title), (345, '1. Use the same Wi-Fi as this device'), (380, '2. Scan the code with your phone'),
                          (415, '3. Fill in the form and press Send'), (475, 'Or type this in a phone browser:'), (510, url)):
            self.addControl(xbmcgui.ControlLabel(455, top, 435, 36, text, textColor='0xFFFFFFFF'))
        button = xbmcgui.ControlButton(455, 620, 220, 56, 'Cancel', gold, blue, alignment=6,
                                       textColor='0xFFFFFFFF', focusedColor='0xFF000000')
        self.addControl(button)
        self.setFocus(button)

    def onControl(self, control):
        self.cancelled = True

    def onAction(self, action):
        if action.getId() in (9, 10, 92, 110, 216):  # back / previous menu / close
            self.cancelled = True


def ask(title, check=lambda value: '', qr=True):
    """Shows the QR code, or just the web address. Returns the playlist sent from the phone, or None."""
    ip = local_ip()
    if not ip:
        xbmcgui.Dialog().ok(title, 'Connect this device to Wi-Fi or Ethernet first.')
        return None
    token = str(100000 + secrets.randbelow(900000))
    try:
        server = Server(title, token, check)
    except OSError:
        xbmcgui.Dialog().ok(title, 'Could not start phone setup on this device.')
        return None
    url = 'http://%s:%d/%s' % (ip, server.port, token)
    folder, files, screen = xbmcvfs.translatePath(xbmcaddon.Addon().getAddonInfo('profile')), [], None
    monitor, end = xbmc.Monitor(), time.time() + MINUTES * 60
    if not qr:
        box = xbmcgui.DialogProgress()  # Kodi's own window, so it works on every device
        box.create(title, 'On a phone using the same Wi-Fi, open a browser and type:\n%s\nThen fill in the form and press Send.' % url)
        try:
            while not (server.result or box.iscanceled() or time.time() > end or monitor.waitForAbort(0.1)):
                server.step()
            return server.result
        finally:
            box.close()
            server.close()
    try:
        os.makedirs(folder, exist_ok=True)
        # New file names each time, so Kodi never shows an old code from its picture cache.
        files = [os.path.join(folder, 'phone_%s_%s.png' % (token, n)) for n in ('qr', 'dark', 'blue', 'gold')]
        qr_png(files[0], url)
        for path, colour in zip(files[1:], ((11, 20, 38), (23, 37, 68), (255, 212, 0))):
            _png(path, [[colour] * 8] * 8)
        screen = _Screen()
        screen.build(files[0], files[1], files[2], files[3], url, title)
        screen.show()
        while not (server.result or screen.cancelled or time.time() > end or monitor.waitForAbort(0.1)):
            server.step()
        return server.result
    finally:
        if screen:
            screen.close()
        server.close()
        for path in files:
            try:
                os.remove(path)
            except OSError:
                pass
