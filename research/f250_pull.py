"""Pull daily Yahoo data for the FTSE 250 sleeve test. Usage: python3 research/f250_pull.py <data_dir>/daily.parquet"""
import yfinance as yf, pandas as pd, numpy as np, warnings, sys
warnings.filterwarnings("ignore")
sys.path.insert(0, "/Users/leeslater/projects/sd-desk")
from fetch_data import _extract_ohlcv, _clean_spikes
syms = ["^FTMC","^FTAS","^FTSE","MIDD.L","XMCX.L","HMCX.L","VMID.L","VMIG.L","S250.L","CUKX.L","CSP1.L","SJPA.L","SWDA.L","IGLS.L","GBP=X","DFSVX","DISVX","AVSG.L"]
out = {}
for s in syms:
    d = _clean_spikes(_extract_ohlcv(yf.download(s, period="max", interval="1d", auto_adjust=True, progress=False)))
    out[s] = d["close"]
    # flag big daily jumps left
    r = d["close"].pct_change().abs()
    big = r[r > 0.15]
    print(s, d.index[0].date(), len(d), "jumps>15%:", [(i.date(), round(v,2)) for i, v in big.items()][:6])
pd.DataFrame(out).to_parquet(sys.argv[1])
