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

## What each guide says about the app's own shortcuts

A guide can have a `native` part: a short section about what the call app or macOS can already do without
Muffle (its own mute key, its push to talk setting, a Terminal line, a Shortcuts recipe). It sits right under the
introduction, because that is the question most visitors arrive with.

```
"native": {
  "title": "Zoom's own ways to mute on a Mac",
  "items": ["...", "..."],
  "ordered": true,            optional: numbered steps instead of a list
  "code": "...",              optional: a block shown after the item named in code_after
  "code_after": 1
}
```

`ordered`, `code` and `code_after` are never translated. A language shows the section only once its own file
has it (`OWN_ONLY` in `build.py`), so a page never mixes two languages.

## Pages that exist only where they are translated

`EXTRA_PAGES` in `build.py` lists pages that are built only for the languages whose own file has the key:

| Key | Address | What it is |
|---|---|---|
| `compare` | `/mac-mic-mute-apps/` | Muffle next to the other mic mute apps for the Mac |
| `about` | `/about/` | what Muffle is, who makes it, version history, other things with the same name |

Today both are English only. To add a language, translate the key in that language's file and build.
To remove a page everywhere, take its line out of `EXTRA_PAGES`, delete its folder in both repositories and build.

The comparison page names other apps and their prices. Check those facts against the stores before every larger
update, and change the date in `compare.updated`.

## Files for search engines and AI assistants

The build writes these for each address:

- `llms.txt`: a short description, the facts in one place and a link to every page
- `llms-full.txt`: the whole English site as plain text, for assistants that read one file
- `robots.txt`: every crawler is welcome, with the AI crawlers named one by one (`AI_CRAWLERS` in `build.py`)
- structured data on every page: the app, the company and the site are one linked graph, and each guide adds
  its steps, questions and breadcrumbs

## After a new version of the app is live

In `build.py` change `VERSION` (it goes into the structured data; `RELEASED` stays the day of the first release).
In `content/en.json` change the "Current version" line in `about.facts` and add the version to the history in
`about.after` (the "Version history" part). Then build and publish. Do this only once the version is really in the App Store.

## Translations

```
python3 site/check_content.py de fr   # compare languages with English
```

It reports missing or extra keys, lists of a different length, changed slugs and em or en dashes.
The numbers in a sentence (such as 75 and 0 in the Terminal line) must stay as they are.

## Moving the guides to muffleapp.com later

1. In `site/build.py` set `OLD_CANONICAL = ()` and build. Every page now names muffleapp.com.
2. Publish both copies and check them.
3. Redirect the old addresses with a real 301. GitHub Pages cannot do that for a custom domain, so it needs a
   change in the DNS of spendryapp.com (for example pointing `muffle` at a service that redirects).
4. In Google Search Console use Change of Address from the old property to the new one, and submit both sitemaps.

Until step 3 is possible the old copy keeps serving the guides, which is safe: nothing a visitor or a search
engine already knows stops working.
