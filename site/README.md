# The Muffle site

One source, two addresses.

| Address | Repository | Folder on this Mac |
|---|---|---|
| https://muffleapp.com | `josephgvn/muffle-site` | `~/Developer/Muffle-Site` |
| https://muffle.spendryapp.com | `josephgvn/Muffle-Policies` (this one) | `~/Developer/Muffle-Policies` |

`python3 site/build.py` writes the same pages into both folders. What differs is which address each page names
as its canonical one:

- the home page, support, privacy and every page that is not a guide: **muffleapp.com**
- the guides and the guides index: **muffle.spendryapp.com**, because that is where they rank today

Both copies serve every page, so no link breaks, and search engines are told which copy to show.
Each address has its own `CNAME`, `robots.txt`, `sitemap.xml` (only the pages it owns) and `404.html`.

## Everyday work

```
python3 site/build.py                 # both copies
python3 site/verify_site.py           # check the copy for muffle.spendryapp.com
python3 site/verify_site.py new       # check the copy for muffleapp.com
```

Then commit and push both repositories, wait for GitHub Pages, and tell the search engines:

```
python3 site/indexnow.py              # muffle.spendryapp.com
python3 site/indexnow.py new          # muffleapp.com
```

The text of the site lives in `site/content/<language>.json`. English is the source; a key that a language
does not have falls back to English.

## Moving the guides to muffleapp.com later

1. In `site/build.py` set `OLD_CANONICAL = ()` and build. Every page now names muffleapp.com.
2. Publish both copies and check them.
3. Redirect the old addresses with a real 301. GitHub Pages cannot do that for a custom domain, so it needs a
   change in the DNS of spendryapp.com (for example pointing `muffle` at a service that redirects).
4. In Google Search Console use Change of Address from the old property to the new one, and submit both sitemaps.

Until step 3 is possible the old copy keeps serving the guides, which is safe: nothing a visitor or a search
engine already knows stops working.
