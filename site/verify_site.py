"""Checks every built page of the Muffle site: links and images resolve, JSON-LD parses, hreflang is complete,
images carry alt/width/height, titles and descriptions are sane, and every page names the right canonical address.

    python3 site/verify_site.py          the copy for muffle.spendryapp.com (this repository)
    python3 site/verify_site.py new      the copy for muffleapp.com (~/Developer/Muffle-Site)

Both copies hold the same pages, so a link to either address is checked against the files of the copy at hand."""
import glob, json, os, re, sys
from html.parser import HTMLParser
from urllib.parse import urlparse, unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build  # noqa: E402  (the addresses and which pages are canonical where)

TARGET = sys.argv[1] if len(sys.argv) > 1 else "old"
BASE, ROOT = build.TARGETS[TARGET]
HOSTS = (build.OLD_BASE, build.NEW_BASE)

class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs, self.ids, self.imgs, self.ld, self.alts, self.meta = [], set(), [], [], [], {}
        self.title = ""; self._in_title = False; self._in_ld = False; self._ld = ""; self.canonical = None
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a: self.ids.add(a["id"])
        for k in ("href", "src"):
            if k in a and tag not in ("link",) or (tag == "link" and k == "href" and a.get("rel") in ("stylesheet", "icon", "apple-touch-icon", "preload", "manifest")):
                if k in a: self.refs.append((tag, a[k]))
        if "srcset" in a:
            for part in a["srcset"].split(","):
                self.refs.append((tag, part.strip().split(" ")[0]))
        if tag == "img": self.imgs.append(a)
        if tag == "link" and a.get("rel") == "alternate" and "hreflang" in a: self.alts.append((a["hreflang"], a["href"]))
        if tag == "link" and a.get("rel") == "canonical": self.canonical = a.get("href")
        if tag == "meta" and "name" in a: self.meta[a["name"]] = a.get("content", "")
        if tag == "meta" and "property" in a: self.meta[a["property"]] = a.get("content", "")
        if tag == "title": self._in_title = True
        if tag == "script" and a.get("type") == "application/ld+json": self._in_ld = True; self._ld = ""
    def handle_endtag(self, tag):
        if tag == "title": self._in_title = False
        if tag == "script" and self._in_ld: self._in_ld = False; self.ld.append(self._ld)
    def handle_data(self, data):
        if self._in_title: self.title += data
        if self._in_ld: self._ld += data

def resolve(page_path, ref):
    u = urlparse(ref)
    if u.scheme in ("mailto", "tel", "javascript"): return None
    if u.scheme in ("http", "https"):
        if not ref.startswith(HOSTS): return None
        path = u.path
        target = os.path.join(ROOT, path.lstrip("/"))
    else:
        if not u.path: return ("#", u.fragment)
        target = os.path.normpath(os.path.join(os.path.dirname(page_path), unquote(u.path)))
    if target.endswith("/") or os.path.isdir(target): target = os.path.join(target, "index.html")
    return (target, u.fragment)

# Search engine verification files (google<hex>.html) are not pages.
pages = [p for p in glob.glob(os.path.join(ROOT, "**", "*.html"), recursive=True)
         if "/site/" not in p and "/node_modules/" not in p and not re.fullmatch(r"google[0-9a-f]+\.html", os.path.basename(p))]
problems = []
langs = set()
LANG_FOLDERS = {build.prefix(code).rstrip("/") for code in build.LANGS if code != "en"}
for path in pages:
    html = open(path, encoding="utf-8").read()
    pg = Page(); pg.feed(html)
    rel = os.path.relpath(path, ROOT)
    for tag, ref in pg.refs:
        r = resolve(path, ref)
        if r is None: continue
        target, frag = r
        if target == "#":
            if frag and frag not in pg.ids: problems.append(f"{rel}: missing #{frag}")
            continue
        if not os.path.exists(target): problems.append(f"{rel}: broken {ref}")
    for img in pg.imgs:
        if "alt" not in img: problems.append(f"{rel}: img without alt {img.get('src')}")
        if not ("width" in img and "height" in img): problems.append(f"{rel}: img without size {img.get('src')}")
    for block in pg.ld:
        try: json.loads(block)
        except Exception as e: problems.append(f"{rel}: bad JSON-LD {e}")
    if "404" not in rel and "privacy.html" not in rel:
        if not pg.title.strip(): problems.append(f"{rel}: no title")
        d = pg.meta.get("description", "")
        if not (50 <= len(d) <= 320): problems.append(f"{rel}: description length {len(d)}")
        if not pg.canonical: problems.append(f"{rel}: no canonical")
        else:
            # The canonical address is the page's own path on the host that owns it (guides: old, the rest: new).
            own = "" if rel == "index.html" else rel[:-len("index.html")] if rel.endswith("index.html") else rel
            first = own.split("/")[0]
            bare = own[len(first) + 1:] if first in LANG_FOLDERS else own
            want = f"{build.base_for(bare)}/{own}"
            if pg.canonical != want: problems.append(f"{rel}: canonical {pg.canonical} (expected {want})")
        codes = [c for c, _ in pg.alts]
        langs.add(len(codes))
        for code, href in pg.alts:
            t = resolve(path, href)
            if t and t[0] != "#" and not os.path.exists(t[0]): problems.append(f"{rel}: hreflang {code} -> missing {href}")
# The sitemap lists only pages this address owns, and each of them exists.
locs = re.findall(r"<loc>([^<]+)</loc>", open(os.path.join(ROOT, "sitemap.xml"), encoding="utf-8").read())
for loc in locs:
    if not loc.startswith(BASE + "/"): problems.append(f"sitemap.xml: {loc} is not on {BASE}")
    target = os.path.join(ROOT, loc[len(BASE) + 1:])
    if target.endswith("/") or os.path.isdir(target): target = os.path.join(target, "index.html")
    if not os.path.exists(target): problems.append(f"sitemap.xml: {loc} has no file")
cname = open(os.path.join(ROOT, "CNAME")).read().strip()
if cname != BASE.split("://", 1)[1]: problems.append(f"CNAME is {cname}")
print(f"{TARGET} ({BASE}): {len(pages)} pages checked, {len(locs)} in the sitemap, hreflang counts per page: {sorted(langs)}")
for p in problems[:60]: print(p)
print(f"{len(problems)} problem(s)")
