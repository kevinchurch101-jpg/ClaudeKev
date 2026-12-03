"""Pull DataGolf's live in-play feed for the Hero and write live/hero.json.

Run by .github/workflows/live.yml. Needs the DATAGOLF_KEY secret.
Standard library only, so the workflow needs no install step.
The file is rewritten only when DataGolf's numbers change, so quiet
stretches make no commits.
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

KEY = os.environ.get("DATAGOLF_KEY", "")
TOUR = os.environ.get("DG_TOUR", "pga")
EVENT_MATCH = os.environ.get("EVENT_MATCH", "Hero")
OUT = sys.argv[1] if len(sys.argv) > 1 else "live/hero.json"
BASE = "https://feeds.datagolf.com/"


def get(path, **params):
    params.update(key=KEY, file_format="json")
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "claudekev-live"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "replace").replace(KEY, "***") if KEY else ""
        # ::error:: shows up in the run summary, readable without the logs.
        print(f"::error::DataGolf {path} returned HTTP {e.code}: {body}")
        sys.exit(1)
    except (urllib.error.URLError, ValueError) as e:
        print(f"::error::DataGolf {path} failed: {str(e).replace(KEY, '***') if KEY else e}")
        sys.exit(1)


def first_last(name):
    """DataGolf writes 'Kim, Si Woo'; the site writes 'Si Woo Kim'."""
    if "," in name:
        last, first = [s.strip() for s in name.split(",", 1)]
        return f"{first} {last}"
    return name.strip()


def num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def rows(feed):
    data = feed.get("data", []) if isinstance(feed, dict) else feed
    return {p.get("dg_id") or p.get("player_name"): p for p in data}


def prob_scale(rs):
    """odds_format=percent has come back as 0-1 and as 0-100; normalise to 0-1."""
    total = sum(num(p.get("win")) or 0 for p in rs.values())
    return 100.0 if total > 1.5 else 1.0


def build(plain, dh):
    info = plain.get("info", {}) if isinstance(plain, dict) else {}
    event = info.get("event_name", "")
    out = {
        "event": event,
        "round": info.get("current_round"),
        "dg_updated": info.get("last_update") or info.get("last_updated"),
    }
    if EVENT_MATCH.lower() not in event.lower():
        out["status"] = "other_event"
        out["players"] = []
        return out

    a, b = rows(plain), rows(dh)
    sa, sb = prob_scale(a), prob_scale(b)
    players = []
    for k, p in a.items():
        q = b.get(k, {})

        def pr(src, field, scale):
            v = num(src.get(field))
            return None if v is None else round(v / scale, 4)

        players.append({
            "name": first_last(p.get("player_name", "")),
            "pos": str(p.get("current_pos") or ""),
            "total": num(p.get("current_score")),
            "today": num(p.get("today")),
            "thru": p.get("thru"),
            "rounds": [num(p.get(f"R{i}")) for i in range(1, 5)],
            "win": pr(p, "win", sa),
            "top_5": pr(p, "top_5", sa),
            "top_10": pr(p, "top_10", sa),
            # Dead-heat adjusted: what a top-5 ticket is actually expected to return.
            "top_5_dh": pr(q, "top_5", sb),
        })
    players.sort(key=lambda r: (r["total"] is None, r["total"] if r["total"] is not None else 0, -(r["win"] or 0)))
    out["status"] = "live"
    out["players"] = players
    return out


def main():
    if not KEY:
        print("::error::DATAGOLF_KEY is not set (add it under Settings > Secrets and variables > Actions)")
        sys.exit(1)
    plain = get("preds/in-play", tour=TOUR, dead_heat="no", odds_format="percent")
    dh = get("preds/in-play", tour=TOUR, dead_heat="yes", odds_format="percent")
    new = build(plain, dh)

    try:
        with open(OUT) as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    strip = lambda d: {k: v for k, v in d.items() if k != "fetched"}
    if strip(old) == strip(new):
        print(f"::notice::No change from DataGolf ({new['event']!r}, round {new.get('round')}, {new['status']})")
        return
    new["fetched"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(new, f, separators=(",", ":"))
    lead = new["players"][0] if new["players"] else {}
    print(f"::notice::Wrote {OUT}: {new['event']!r}, round {new.get('round')}, status {new['status']}, "
          f"{len(new['players'])} players, leader {lead.get('name')} {lead.get('pos')} {lead.get('total')}, DG updated {new.get('dg_updated')}")


if __name__ == "__main__":
    main()
