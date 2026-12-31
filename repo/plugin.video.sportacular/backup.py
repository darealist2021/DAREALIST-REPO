"""Opens a Sportacular app backup: salt(16) + iv(12) + AES-256-GCM(gzip(json))."""
import gzip, hashlib, hmac

def _mul2(a): return ((a << 1) ^ (0x1b if a & 128 else 0)) & 255

def _sbox():
    exp, x = [], 1
    for _ in range(255):
        exp.append(x); x ^= _mul2(x)
    log = {v: i for i, v in enumerate(exp)}
    out = []
    for i in range(256):
        b = exp[(255 - log[i]) % 255] if i else 0
        s = b
        for n in range(1, 5): s ^= ((b << n) | (b >> (8 - n))) & 255
        out.append(s ^ 0x63)
    return out
S = _sbox()

def _expand(key):
    w = [list(key[i:i+4]) for i in range(0, 32, 4)]
    rc = 1
    for i in range(8, 60):
        t = w[-1]
        if i % 8 == 0:
            t = [S[b] for b in t[1:] + t[:1]]; t[0] ^= rc; rc = _mul2(rc)
        elif i % 8 == 4: t = [S[b] for b in t]
        w.append([a ^ b for a, b in zip(w[i-8], t)])
    return [sum(w[i:i+4], []) for i in range(0, 60, 4)]

def _block(rk, data):
    s = [a ^ b for a, b in zip(data, rk[0])]
    for r in range(1, 15):
        s = [S[s[(i + 4 * (i % 4)) % 16]] for i in range(16)]
        if r < 14:
            m = []
            for c in range(0, 16, 4):
                a = s[c:c+4]; t = a[0] ^ a[1] ^ a[2] ^ a[3]
                m += [a[i] ^ t ^ _mul2(a[i] ^ a[(i+1) % 4]) for i in range(4)]
            s = m
        s = [a ^ b for a, b in zip(s, rk[r])]
    return bytes(s)

def _gmul(x, y):
    z = 0
    for i in range(127, -1, -1):
        if (x >> i) & 1: z ^= y
        y = (y >> 1) ^ (0xe1 << 120) if y & 1 else y >> 1
    return z

def open_backup(blob, code):
    salt, iv, body, tag = blob[:16], blob[16:28], blob[28:-16], blob[-16:]
    rk = _expand(hashlib.pbkdf2_hmac('sha1', code.encode(), salt, 120000, 32))
    ctr = lambda n: _block(rk, iv + n.to_bytes(4, 'big'))
    h = int.from_bytes(_block(rk, bytes(16)), 'big')
    g = 0
    padded = body + bytes(-len(body) % 16) + bytes(8) + (len(body) * 8).to_bytes(8, 'big')
    for i in range(0, len(padded), 16):
        g = _gmul(g ^ int.from_bytes(padded[i:i+16], 'big'), h)
    check = bytes(a ^ b for a, b in zip(g.to_bytes(16, 'big'), ctr(1)))
    if not hmac.compare_digest(check, tag): raise ValueError('bad code')
    plain = bytearray()
    for i in range(0, len(body), 16):
        plain += bytes(a ^ b for a, b in zip(body[i:i+16], ctr(i // 16 + 2)))
    return gzip.decompress(bytes(plain)).decode('utf-8')
