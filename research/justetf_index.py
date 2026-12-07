"""Tag every justETF equity ETF with its index name.

One screener request per index (about 1,174), so a run takes about 10 minutes.
Writes research/data/justetf_index.csv (isin, index). Run after justetf_cheap.py:
    python3 research/justetf_index.py
"""
import html
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote_plus

import pandas as pd
import requests

from justetf_cheap import BASE, QS, UA, body


def session(tries=5):
    """Open a screener page and return (session, table endpoint URL, index names)."""
    for attempt in range(tries):
        try:
            return _session()
        except (RuntimeError, requests.RequestException):
            time.sleep(20 * (attempt + 1))
    sys.exit("justETF did not serve the screener page. Rerun later to resume.")


def _session():
    s = requests.Session()
    s.headers["User-Agent"] = UA
    page = s.get(f"{BASE}?{QS}", timeout=30).text
    m = re.search(r"(\d+-\d+\.\d+-container-tabsContentContainer-tabsContentRepeater-1-"
                  r"container-content-etfsTablePanel)&", page)
    sel = re.search(r"<select[^>]*indicies[^>]*>(.*?)</select>", page, re.S)
    if not (m and sel):
        raise RuntimeError("Index list or table endpoint not found.")
    names = [html.unescape(t).strip()
             for t in re.findall(r'<option[^>]*value="\d+"[^>]*>(.*?)</option>', sel.group(1), re.S)]
    return s, f"{BASE}?{m.group(1)}&{QS}&_wicket=1", names


def main():
    data = Path(__file__).parent / "data"
    ckpt = data / "justetf_index_progress.csv"
    done = pd.read_csv(ckpt) if ckpt.exists() else pd.DataFrame(columns=["name", "isin"])
    seen = set(done["name"])
    s, url, names = session()
    rows, empty = done.values.tolist(), []
    for k, name in enumerate(names):
        if name in seen:
            continue
        got = []
        for enc in (quote_plus(name), quote_plus(quote_plus(name))):
            start = 0
            while True:
                b = body(start, 100, k + 2)
                b["etfsParams"] = f"search=ETFS&assetClass=class-equity&index={enc}&query="
                for attempt in range(4):
                    try:
                        js = s.post(url, data=b, timeout=30,
                                    headers={"X-Requested-With": "XMLHttpRequest"}).json()
                        break
                    except (ValueError, requests.RequestException):
                        time.sleep(10 * (attempt + 1))
                        s, url, _ = session()
                else:
                    sys.exit(f"Gave up at index {k} ({name}). Rerun to resume.")
                got += [r["isin"] for r in js["data"]]
                start += 100
                time.sleep(0.6)
                if start >= (js.get("recordsFiltered") or 0):
                    break
            if got:
                break
        if not got:
            empty.append(name)
            got = [""]
        rows += [[name, i] for i in got]
        if k % 50 == 0:
            pd.DataFrame(rows, columns=["name", "isin"]).to_csv(ckpt, index=False)
            print(f"{k}/{len(names)} indexes, {sum(1 for r in rows if r[1])} tags", flush=True)
    allr = pd.DataFrame(rows, columns=["name", "isin"])
    allr.to_csv(ckpt, index=False)
    df = allr[allr["isin"].fillna("") != ""].drop_duplicates("isin").rename(columns={"name": "index"})
    path = data / "justetf_index.csv"
    df[["isin", "index"]].to_csv(path, index=False)
    ckpt.unlink()
    print(f"{len(df)} funds tagged -> {path}. Indexes with no fund: {len(empty)}")
    print("No fund:", empty[:20])


if __name__ == "__main__":
    main()
