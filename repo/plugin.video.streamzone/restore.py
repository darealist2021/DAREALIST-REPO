"""Restore accounts from a STREAM ZONE app share code."""
import base64, hashlib, json, re
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen
from urllib.error import HTTPError

DOCS = 'https://firestore.googleapis.com/v1/projects/streamzone-51d8e/databases/(default)/documents/shares/'
KEY = 'AIzaSyCtvG6wNbtVBEB7xekwND7oHNvoUdi9Oyo'


def _xt(a):
    return ((a << 1) ^ (0x1B if a & 0x80 else 0)) & 255


def _sbox():
    box, p, q = [0x63] * 256, 1, 1
    while True:
        p ^= _xt(p)
        for s in (1, 2, 4):
            q = (q ^ (q << s)) & 255
        if q & 0x80:
            q ^= 0x09
        x = q
        for s in (1, 2, 3, 4):
            x ^= ((q << s) | (q >> (8 - s))) & 255
        box[p] = x ^ 0x63
        if p == 1:
            return box


S = _sbox()


def _expand(key):
    w = [list(key[i:i + 4]) for i in range(0, 32, 4)]
    rcon = 1
    for i in range(8, 60):
        t = list(w[-1])
        if i % 8 == 0:
            t = [S[b] for b in t[1:] + t[:1]]
            t[0] ^= rcon
            rcon = _xt(rcon)
        elif i % 8 == 4:
            t = [S[b] for b in t]
        w.append([a ^ b for a, b in zip(w[i - 8], t)])
    return [sum(w[i:i + 4], []) for i in range(0, 60, 4)]


def _block(rk, data):
    s = [a ^ b for a, b in zip(data, rk[0])]
    for r in range(1, 15):
        s = [S[s[(i + 4 * (i % 4)) % 16]] for i in range(16)]
        if r < 14:
            for c in range(0, 16, 4):
                a = s[c:c + 4]
                t = a[0] ^ a[1] ^ a[2] ^ a[3]
                for i in range(4):
                    s[c + i] = a[i] ^ t ^ _xt(a[i] ^ a[(i + 1) % 4])
        s = [a ^ b for a, b in zip(s, rk[r])]
    return s


def decrypt(code, raw):
    """AES-256-GCM as used by the app (12-byte IV first, 16-byte tag last)."""
    rk = _expand(hashlib.pbkdf2_hmac('sha1', code.encode(), b'streamzone-share', 120000, 32))
    iv, body, out = raw[:12], raw[12:-16], bytearray()
    for n in range(0, len(body), 16):
        stream = _block(rk, iv + (n // 16 + 2).to_bytes(4, 'big'))
        out += bytes(a ^ b for a, b in zip(body[n:n + 16], stream))
    return out.decode('utf-8')


def download(code):
    name = hashlib.sha256(('share:' + code).encode()).hexdigest()
    try:
        with urlopen(DOCS + name + '?key=' + KEY, timeout=30) as r:
            data = json.load(r)['fields']['data']['stringValue']
    except HTTPError as e:
        if e.code in (403, 404):
            raise ValueError('That code is wrong or has expired.')
        raise
    return decrypt(code, base64.b64decode(data))


def accounts(text):
    lines = text.split('\n')
    if lines[0] != 'STREAMZONE1':
        raise ValueError('This is not a STREAM ZONE backup.')
    links, names = [lines[1]], {}
    for line in lines[2:]:
        if line.startswith('playlist:'):
            links.append(line[9:])
        elif line.startswith('pname:') and '\t' in line:
            name, link = line[6:].split('\t', 1)
            names[link] = name
    for link in dict.fromkeys(links):
        name = names.get(link, '')
        if link.startswith('stalker|') and link.count('|') == 2:
            _, url, mac = link.split('|')
            yield 's', name, {'s_url': url, 's_mac': mac}
        elif link.startswith(('http://', 'https://')):
            u = urlsplit(link)
            q = parse_qs(u.query)
            if u.path.endswith('/get.php') and 'username' in q and 'password' in q:
                base = '%s://%s%s' % (u.scheme, u.netloc, u.path[:-8])
                yield 'x', name, {'x_url': base, 'x_user': q['username'][0], 'x_pass': q['password'][0]}
            else:
                yield 'm3u', name, {'m3u': link}


def run(addon, dialog):
    code = re.sub(r'[^A-Za-z0-9]', '', dialog.input('Enter share code')).upper()
    if not code:
        return
    added = skipped = 0
    for prefix, name, values in accounts(download(code)):
        slots = ['', '2', '3', '4', '5']
        if any(all(addon.getSetting(k + n) == v for k, v in values.items()) for n in slots):
            continue
        first = next(iter(values))
        free = next((n for n in slots if not addon.getSetting(first + n)), None)
        if free is None:
            skipped += 1
            continue
        for k, v in values.items():
            addon.setSetting(k + free, v)
        addon.setSetting(prefix + '_name' + free, name)
        added += 1
    msg = 'Accounts restored: %d' % added
    if skipped:
        msg += '\nNo free slot for: %d' % skipped
    dialog.ok('STREAM ZONE IPTV', msg)
