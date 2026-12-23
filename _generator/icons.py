"""Ikony aplikacji do kafelków okładki.

Dla każdego repo szukamy ikony w tej kolejności:
  1. _generator/icons/<repo>.svg|png|webp  — ręcznie podmieniona albo narysowana ikona (zawsze wygrywa)
  2. PNG aplikacji: build/icon.png, icon.png, assets/icon.png, …/icons/icon-512.png, logo-1024.png …
  3. adaptacyjna ikona Androida (mipmap-anydpi*/ic_launcher.xml) przeliczona na SVG
  4. mipmap-xxxhdpi/ic_launcher.png, potem icon.svg / logo.svg / favicon.svg
Gdy nic nie ma, load() zwraca None, a kafelek dostaje literę nazwy.

load() zwraca (data-URI, pełny_kafel). pełny_kafel=False oznacza sam znak na przezroczystym tle.
"""
import base64, glob, io, os, re, subprocess
import xml.etree.ElementTree as ET
from PIL import Image

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icons')
PX = 160                                       # bok osadzanej bitmapy
A = '{http://schemas.android.com/apk/res/android}'
AAPT = '{http://schemas.android.com/aapt}'

def _uri(mime, data):
    return f'data:{mime};base64,' + base64.b64encode(data).decode()

# ---------------------------------------------------------------- bitmapy
def _raster(path):
    im = Image.open(path).convert('RGBA')
    if min(im.size) < 48 or abs(im.width - im.height) > 0.04 * max(im.size): return None
    box = im.getchannel('A').point(lambda a: 255 if a > 40 else 0).getbbox()   # bez marginesu i cienia
    if not box: return None
    x0, y0, x1, y1 = box
    side = max(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    l, t = round(cx - side / 2), round(cy - side / 2)
    im = im.crop((l, t, l + side, t + side))
    # kafel = środki krawędzi i okolice rogów są kryjące; inaczej to sam znak
    al, k = im.getchannel('A'), side - 1
    pts = [(.5, .02), (.5, .98), (.02, .5), (.98, .5), (.25, .04), (.75, .04), (.25, .96), (.75, .96), (.1, .1), (.9, .1), (.1, .9), (.9, .9)]
    full = all(al.getpixel((round(a * k), round(b * k))) > 200 for a, b in pts)
    im = im.resize((PX, PX), Image.LANCZOS)
    if full:                                   # rogi przezroczyste w oryginale wypełnia powiększona kopia
        b = round(PX * 1.3); o = (b - PX) // 2
        im = Image.alpha_composite(im.resize((b, b), Image.LANCZOS).crop((o, o, o + PX, o + PX)), im)
    buf = io.BytesIO(); im.save(buf, 'WEBP', quality=90, method=6)
    return _uri('image/webp', buf.getvalue()), full

def _png_rank(p):
    """Im mniej, tym lepiej; None = to nie jest ikona aplikacji."""
    low = p.lower(); base = os.path.basename(low)
    if not re.fullmatch(r'(app[-_]?)?(icon|logo)([-_@]?\d+(x\d+)?)?\.(png|webp)', base): return None
    if any(x in low for x in ('node_modules', '/res/', 'android-res', 'docs/', 'modules/', '/ios/', 'test')): return None
    size = max([int(n) for n in re.findall(r'\d+', base)] or [512])
    return (base.startswith('logo') or 'logo' in base, 'build/' not in low, size < 128, low.count('/'), -size, low)

# ---------------------------------------------------------------- Android: VectorDrawable → SVG
class _Res:
    def __init__(self, root, files):
        self.root, self.files, self.n = root, files, 0
        self.colors = {}
        for f in files:
            if re.search(r'/values/[^/]+\.xml$', f):
                try: r = ET.parse(os.path.join(root, f)).getroot()
                except ET.ParseError: continue
                for c in r.iter('color'): self.colors[c.get('name')] = (c.text or '').strip()

    def color(self, v):
        """→ (kolor, alfa)"""
        for _ in range(6):
            if v.startswith('@android:color/'): return {'white': ('#ffffff', 1), 'black': ('#000000', 1)}.get(v.split('/')[1], ('none', 0))
            if v.startswith('@color/'): v = self.colors.get(v.split('/')[1], '#00000000')
        h = v.lstrip('#')
        if not re.fullmatch(r'[0-9a-fA-F]+', h): return 'none', 0
        if len(h) in (3, 4): h = ''.join(c * 2 for c in h)
        if len(h) == 6: h = 'ff' + h
        if len(h) != 8: return 'none', 0
        return '#' + h[2:].lower(), int(h[:2], 16) / 255

    def find(self, ref):
        kind, name = ref.lstrip('@').split('/')
        c = [f for f in self.files if re.search(rf'/{kind}[^/]*/{re.escape(name)}\.(xml|png|webp)$', f)]
        c.sort(key=lambda f: (not f.endswith('.xml'), -['mdpi', 'hdpi', 'xhdpi', 'xxhdpi', 'xxxhdpi'].index(m.group(1)) if (m := re.search(r'-(x*[mh]dpi)', f)) else 1, f))
        return c[0] if c else None

    def gradient(self, g, defs):
        self.n += 1; gid = f'g{self.n}'
        st = [(i.get(A + 'offset', '0'), i.get(A + 'color', '#000')) for i in g.findall('item')]
        if not st:
            st = [(o, g.get(A + k)) for o, k in (('0', 'startColor'), ('.5', 'centerColor'), ('1', 'endColor')) if g.get(A + k)]
        stops = ''.join('<stop offset="%s" stop-color="%s" stop-opacity="%.3g"/>' % (o, *self.color(c)) for o, c in st)
        f = lambda k, d='0': re.sub(r'[^\d.\-]', '', g.get(A + k, d)) or d
        if g.get(A + 'type') == 'radial':
            defs.append(f'<radialGradient id="{gid}" gradientUnits="userSpaceOnUse" cx="{f("centerX")}" cy="{f("centerY")}" r="{f("gradientRadius", "54")}">{stops}</radialGradient>')
        else:
            defs.append(f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{f("startX")}" y1="{f("startY")}" x2="{f("endX")}" y2="{f("endY")}">{stops}</linearGradient>')
        return f'url(#{gid})'

    def paint(self, el, kind, defs):
        for at in el.findall(AAPT + 'attr'):
            if at.get('name') == f'android:{kind}Color' and at.find('gradient') is not None:
                return self.gradient(at.find('gradient'), defs), 1
        v = el.get(A + kind + 'Color')
        if not v: return 'none', 0
        c, a = self.color(v)
        return c, a * float(el.get(A + kind + 'Alpha', 1))

    def node(self, el, defs):
        g = lambda k, d='0': float(el.get(A + k, d))
        if el.tag == 'path':
            d = re.sub(r'[^\w\s.,+\-]', '', el.get(A + 'pathData', ''))
            fc, fa = self.paint(el, 'fill', defs); sc, sa = self.paint(el, 'stroke', defs)
            rule = ' fill-rule="evenodd"' if el.get(A + 'fillType') == 'evenOdd' else ''
            out = f'<path d="{d}" fill="{fc}" fill-opacity="{fa:.3g}"{rule}'
            if sc != 'none' and sa:
                out += (f' stroke="{sc}" stroke-opacity="{sa:.3g}" stroke-width="{g("strokeWidth"):g}"'
                        f' stroke-linecap="{el.get(A + "strokeLineCap", "butt")}" stroke-linejoin="{el.get(A + "strokeLineJoin", "miter")}"')
            return out + '/>'
        if el.tag == 'group':
            px, py = g('pivotX'), g('pivotY')
            inner = ''
            for c in el:
                if c.tag == 'clip-path':
                    self.n += 1
                    d = re.sub(r'[^\w\s.,+\-]', '', c.get(A + 'pathData', ''))
                    defs.append(f'<clipPath id="c{self.n}"><path d="{d}"/></clipPath>')
                    return self._grp(el, g, px, py, f'<g clip-path="url(#c{self.n})">' + ''.join(self.node(x, defs) for x in el if x.tag != 'clip-path') + '</g>')
                inner += self.node(c, defs)
            return self._grp(el, g, px, py, inner)
        return ''

    @staticmethod
    def _grp(el, g, px, py, inner):
        return (f'<g transform="translate({g("translateX") + px:g} {g("translateY") + py:g}) rotate({g("rotation"):g}) '
                f'scale({g("scaleX", "1"):g} {g("scaleY", "1"):g}) translate({-px:g} {-py:g})">{inner}</g>')

    def layer(self, ref, defs, S=108):
        """Warstwa ikony jako fragment SVG w kwadracie S×S."""
        if 'color/' in ref or ref.startswith('#'):
            c, a = self.color(ref)
            return f'<rect width="{S}" height="{S}" fill="{c}" fill-opacity="{a:.3g}"/>'
        f = self.find(ref)
        return self.file(f, defs, S) if f else ''

    def file(self, f, defs, S=108):
        p = os.path.join(self.root, f)
        if not f.endswith('.xml'):
            im = Image.open(p).convert('RGBA').resize((216, 216), Image.LANCZOS)
            buf = io.BytesIO(); im.save(buf, 'WEBP', quality=90, method=6)
            return f'<image width="{S}" height="{S}" href="{_uri("image/webp", buf.getvalue())}"/>'
        return self.drawable(ET.parse(p).getroot(), defs, S)

    def drawable(self, r, defs, S):
        if r.tag == 'vector':
            w, h = float(r.get(A + 'viewportWidth')), float(r.get(A + 'viewportHeight'))
            return f'<g transform="scale({S / w:g} {S / h:g})">' + ''.join(self.node(c, defs) for c in r) + '</g>'
        if r.tag == 'shape':
            gr, so = r.find('gradient'), r.find('solid')
            fill, a = ('none', 0) if so is None else self.color(so.get(A + 'color', '#0000'))
            if gr is not None:                 # kąt 0 = w prawo, 90 = w górę
                import math
                t = math.radians(float(gr.get(A + 'angle', 0))); dx, dy = math.cos(t) * S / 2, -math.sin(t) * S / 2
                for k, v in (('startX', S/2 - dx), ('startY', S/2 - dy), ('endX', S/2 + dx), ('endY', S/2 + dy)): gr.set(A + k, f'{v:g}')
                fill, a = self.gradient(gr, defs), 1
            return f'<rect width="{S}" height="{S}" fill="{fill}" fill-opacity="{a:.3g}"/>'
        if r.tag in ('layer-list', 'inset'):
            out = ''
            for it in ([r] if r.tag == 'inset' else r.findall('item')):
                ref = it.get(A + 'drawable')
                inner = self.layer(ref, defs, S) if ref else ''.join(self.drawable(c, defs, S) for c in it)
                ins = it.get(A + 'inset', '0')
                k = float(re.sub(r'[^\d.]', '', ins) or 0); k = k / 100 * S if ins.endswith('%') else k
                out += f'<g transform="translate({k:g} {k:g}) scale({(S - 2 * k) / S:g})">{inner}</g>'
            return out
        return ''

def _adaptive(root, files):
    res = _Res(root, files); defs = []
    xs = sorted(f for f in files if re.search(r'/mipmap-anydpi[^/]*/ic_launcher\.xml$', f))
    if xs:
        r = ET.parse(os.path.join(root, xs[0])).getroot()
        body = ''
        for tag in ('background', 'foreground'):
            e = r.find(tag)
            if e is None: continue
            body += res.layer(e.get(A + 'drawable'), defs) if e.get(A + 'drawable') else ''.join(res.drawable(c, defs, 108) for c in e)
        vb = '18 18 72 72'                    # system pokazuje środkowe 72 z 108 dp
    else:
        xs = sorted(f for f in files if re.search(r'/drawable/ic_launcher\.xml$', f))
        if not xs: return None
        body, vb = res.file(xs[0], defs), '0 0 108 108'
    if not body: return None
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="{PX}" height="{PX}">'
           f'<defs>{"".join(defs)}</defs>{body}</svg>')
    return _uri('image/svg+xml', svg.encode()), True

# ---------------------------------------------------------------- wybór
def _svg(path):
    return _uri('image/svg+xml', open(path, 'rb').read()), True

def load(root, repo):
    for p in sorted(glob.glob(os.path.join(glob.escape(HERE), glob.escape(repo) + '.*'))):
        got = _svg(p) if p.endswith('.svg') else _raster(p) if p.endswith(('.png', '.webp')) else None
        if got: return got
    files = subprocess.run(['git', '-C', root, 'ls-files', '-z'], capture_output=True, text=True).stdout.split('\0')
    files = [f for f in files if f and os.path.isfile(os.path.join(root, f))]
    def tries():
        for f in sorted((f for f in files if _png_rank(f)), key=_png_rank): yield lambda f=f: _raster(os.path.join(root, f))
        yield lambda: _adaptive(root, files)
        for f in sorted(f for f in files if re.search(r'/mipmap-xxx?hdpi/ic_launcher\.(png|webp)$', f)): yield lambda f=f: _raster(os.path.join(root, f))
        for f in sorted((f for f in files if re.search(r'(^|/)(icon|logo|favicon)\.svg$', f)), key=lambda f: (f.count('/'), f)): yield lambda f=f: _svg(os.path.join(root, f))
    for t in tries():
        try: got = t()
        except Exception as e:                 # uszkodzona ikona nie może zatrzymać całej okładki
            print(f'ikona {repo}: pominięto ({e})'); got = None
        if got: return got
    return None
