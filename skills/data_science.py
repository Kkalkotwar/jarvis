"""Data science on the user's own files: look, chart, model. All local.

inspect_data profiles a CSV / Excel / JSON / Parquet file; chart_data draws
a chart from its columns; quick_model fits two baseline models and reports
how well they predict and which columns matter. No confirmation needed:
they only read the file (charts go to data/charts).

Latency: a loaded table is kept in memory (by path, sheet and modification
time), so follow-up questions about the same file skip the read; pandas,
matplotlib and scikit-learn are imported in the background a little after
start-up, so the first question doesn't pay for them (~3 s here).
"""

from __future__ import annotations

import base64
import csv
import difflib
import threading
import time
from pathlib import Path

from core.config import Config, path_is_allowed
from skills.registry import boolean, obj, s

_cfg = Config()
MAX_ROWS = 500_000          # read at most this many rows
MODEL_ROWS = 20_000         # model on a sample this size: a few seconds, not minutes
_cache: dict[tuple, object] = {}
_cache_lock = threading.Lock()


def _fmt(x) -> str:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    if x != x:
        return "n/a"
    if 0 < abs(x) < 1e-3:
        return f"{x:.3g}"
    return f"{x:,.4g}" if abs(x) < 1000 else f"{x:,.0f}"


def _sniff(path: Path) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
            return csv.Sniffer().sniff(f.read(65536), delimiters=",;\t|").delimiter
    except Exception:
        return ","


def _load(path: str, sheet: str = ""):
    """(DataFrame, problem). Cached until the file changes."""
    ok, why = path_is_allowed(_cfg, path)
    if not ok:
        return None, why
    p = Path(path).expanduser()
    if not p.is_file():
        return None, f"{p} isn't a file."
    key = (str(p.resolve()), sheet or "", p.stat().st_mtime)
    with _cache_lock:
        if key in _cache:
            return _cache[key], ""
    import pandas as pd

    suffix = p.suffix.lower()
    try:
        if suffix in (".csv", ".txt", ".tsv"):
            df = pd.read_csv(p, sep="\t" if suffix == ".tsv" else _sniff(p), nrows=MAX_ROWS,
                             low_memory=False, encoding_errors="replace")
        elif suffix in (".xlsx", ".xlsm", ".xls"):
            df = pd.read_excel(p, sheet_name=sheet or 0, nrows=MAX_ROWS)
        elif suffix == ".json":
            df = pd.read_json(p)
        elif suffix == ".parquet":
            df = pd.read_parquet(p)
        else:
            return None, f"I can read CSV, Excel, JSON and Parquet files, not '{suffix}'."
    except ImportError as e:
        return None, f"Reading {suffix} files needs a package that isn't installed ({e})."
    except Exception as e:
        return None, f"Couldn't read {p.name}: {e}"
    # Text columns that are really dates ("2024-03-01", "01/03/2024"). Text
    # may be object or pandas' own string type, depending on the version.
    for col in df.columns:
        if (pd.api.types.is_object_dtype(df[col]) or pd.api.types.is_string_dtype(df[col])) \
                and not pd.api.types.is_numeric_dtype(df[col]):
            sample = df[col].dropna().astype(str).head(50)
            if len(sample) and sample.str.contains(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}").mean() > 0.8:
                parsed = pd.to_datetime(df[col], errors="coerce")
                if parsed.notna().mean() > 0.8:
                    df[col] = parsed
    with _cache_lock:
        if len(_cache) >= 4:
            _cache.pop(next(iter(_cache)))
        _cache[key] = df
    return df, ""


def _column(df, name: str):
    """The column called `name`, forgiving case and near misses; or a
    sentence saying which columns exist."""
    if name in df.columns:
        return name, ""
    lower = {str(c).lower(): c for c in df.columns}
    if name.lower() in lower:
        return lower[name.lower()], ""
    close = difflib.get_close_matches(name.lower(), list(lower), n=3, cutoff=0.6)
    if len(close) == 1:
        return lower[close[0]], ""
    cols = ", ".join(map(str, list(df.columns)[:30]))
    return None, f"There's no column '{name}'. Columns: {cols}."


def inspect_data(path: str, sheet: str = "") -> str:
    started = time.perf_counter()
    df, problem = _load(path, sheet)
    if df is None:
        return problem
    import pandas as pd

    rows, cols = df.shape
    lines = [f"{Path(path).name}: {rows:,} rows, {cols} columns"
             + (f" (only the first {MAX_ROWS:,} rows read)" if rows >= MAX_ROWS else "") + "."]
    lines.append("Columns:")
    for col in list(df.columns)[:40]:
        s_ = df[col]
        missing = s_.isna().mean()
        miss = f"; {missing:.0%} missing" if missing else ""
        if pd.api.types.is_bool_dtype(s_):
            vc = s_.value_counts()
            lines.append(f"- {col} (yes/no): " + ", ".join(f"{k} {v:,}" for k, v in vc.items()) + miss)
        elif pd.api.types.is_numeric_dtype(s_):
            d = s_.describe()
            lines.append(f"- {col} (number): mean {_fmt(d['mean'])}, sd {_fmt(d['std'])}, "
                         f"min {_fmt(d['min'])}, median {_fmt(d['50%'])}, max {_fmt(d['max'])}{miss}")
        elif pd.api.types.is_datetime64_any_dtype(s_):
            lines.append(f"- {col} (date): {s_.min():%Y-%m-%d} to {s_.max():%Y-%m-%d}{miss}")
        else:
            vc = s_.astype(str).value_counts()
            top = ", ".join(f"{k} {v:,}" for k, v in vc.head(3).items())
            lines.append(f"- {col} (text, {s_.nunique():,} distinct): {top}{miss}")
    if cols > 40:
        lines.append(f"...and {cols - 40} more columns.")
    num = df.select_dtypes("number")
    if num.shape[1] >= 2:
        corr = num.corr().abs()
        pairs = sorted(((corr.iloc[i, j], num.columns[i], num.columns[j])
                        for i in range(len(corr)) for j in range(i + 1, len(corr))
                        if corr.iloc[i, j] == corr.iloc[i, j]), reverse=True)[:5]
        strong = [f"{a} & {b} {num[a].corr(num[b]):+.2f}" for v, a, b in pairs if v >= 0.3]
        if strong:
            lines.append("Strongest correlations: " + "; ".join(strong) + ".")
    head = df.head(3).iloc[:, :8]
    lines.append("First rows:")
    lines.append("| " + " | ".join(map(str, head.columns)) + " |")
    for _, r in head.iterrows():
        lines.append("| " + " | ".join(_fmt(v) if isinstance(v, float) else str(v) for v in r) + " |")
    lines.append(f"(read in {time.perf_counter() - started:.1f} s)")
    return "\n".join(lines)


def _show(png: Path, title: str) -> bool:
    """In a JARVIS window when pywebview is running (jarvis.py keeps a hidden
    window open for that), else the default image viewer. Not through
    show_visual: that saves every page under data/visuals for later edits,
    and a picture-sized page would clutter it."""
    try:
        import webview

        if webview.windows:
            data = base64.b64encode(png.read_bytes()).decode()
            webview.create_window(
                title or "Chart", width=1100, height=680, background_color="#FFFFFF",
                html=("<html><body style='margin:0;display:flex;align-items:center;"
                      "justify-content:center;height:100vh;background:#fff'>"
                      f"<img src='data:image/png;base64,{data}' "
                      "style='max-width:100%;max-height:100%'></body></html>"))
            return True
    except Exception:
        pass
    from skills.documents import open_file
    return open_file(png)


def chart_data(path: str, y: str, x: str = "", kind: str = "line", aggregate: str = "",
               title: str = "", sheet: str = "", show: bool = True) -> str:
    df, problem = _load(path, sheet)
    if df is None:
        return problem
    import pandas as pd

    from skills.documents import _media_dir, chart_png

    kind = (kind or "line").lower()
    ys = []
    for name in [c.strip() for c in y.split(",") if c.strip()]:
        col, problem = _column(df, name)
        if col is None:
            return problem
        ys.append(col)
    xcol = None
    if x:
        xcol, problem = _column(df, x)
        if xcol is None:
            return problem
    spec = {"type": kind, "title": title or f"{', '.join(map(str, ys))}" + (f" by {xcol}" if xcol else ""),
            "xlabel": str(xcol or ""), "ylabel": ys[0] if len(ys) == 1 else ""}
    if kind in ("hist", "histogram"):
        spec["series"] = {str(c): df[c].dropna().tolist() for c in ys}
    elif xcol is not None and kind != "scatter":
        how = (aggregate or ("mean" if kind == "line" else "sum")).lower()
        if how not in ("sum", "mean", "median", "count", "max", "min"):
            return "aggregate must be sum, mean, median, count, max or min."
        grouped = getattr(df.groupby(xcol)[ys], how)()
        if kind in ("bar", "pie") and not pd.api.types.is_datetime64_any_dtype(df[xcol]) \
                and not pd.api.types.is_numeric_dtype(df[xcol]):
            grouped = grouped.sort_values(ys[0], ascending=False).head(20)
        labels = list(grouped.index)
        spec["x"] = [str(v.date()) if hasattr(v, "date") and kind in ("bar", "pie") else
                     (v if kind == "line" else str(v)) for v in labels]
        spec["series"] = {str(c): grouped[c].tolist() for c in ys}
        if how != "sum" or kind == "line":
            spec["ylabel"] = f"{how} of {ys[0]}" if len(ys) == 1 else how
    else:
        data = df[[xcol, *ys]].dropna() if xcol is not None else df[ys].dropna()
        if len(data) > 5000:
            data = data.sample(5000, random_state=0).sort_index()
        spec["x"] = data[xcol].tolist() if xcol is not None else None
        spec["series"] = {str(c): data[c].tolist() for c in ys}
    try:
        png = chart_png(spec, out_dir=_media_dir())
    except Exception as e:
        return f"Couldn't draw that chart: {e}"
    shown = show and ((_panel("picture", {"title": spec["title"], "path": png}) if kind == "pie" else _panel("chart", spec))
                      or _show(png, spec["title"]))
    facts = []
    for name, vals in list(spec["series"].items())[:3]:
        if vals:
            facts.append(f"{name}: {len(vals):,} values, from {_fmt(min(vals))} to {_fmt(max(vals))}")
    return (f"Chart saved as {png}" + (" and shown on screen" if shown else "") + ". "
            + "; ".join(facts) + ". To put it in a document use ![caption](that path).")


def quick_model(path: str, target: str, features: str = "", task: str = "auto",
                sheet: str = "") -> str:
    started = time.perf_counter()
    df, problem = _load(path, sheet)
    if df is None:
        return problem
    target, problem = _column(df, target)
    if target is None:
        return problem
    import numpy as np
    import pandas as pd
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.metrics import accuracy_score, f1_score, mean_absolute_error, r2_score
    from sklearn.model_selection import train_test_split
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    data = df.dropna(subset=[target])
    if len(data) < 20:
        return f"Only {len(data)} rows have a value for {target}: too few to model."
    sampled = len(data) > MODEL_ROWS
    if sampled:
        data = data.sample(MODEL_ROWS, random_state=0)
    wanted = [c.strip() for c in features.split(",") if c.strip()]
    candidates = []
    for name in wanted or [c for c in data.columns if c != target]:
        col, problem = _column(data, name)
        if col is None:
            return problem
        candidates.append(col)
    num_cols, cat_cols, skipped = [], [], []
    X = pd.DataFrame(index=data.index)
    for col in candidates:
        s_ = data[col]
        if pd.api.types.is_bool_dtype(s_):
            X[col] = s_.astype(float)
            num_cols.append(col)
        elif pd.api.types.is_numeric_dtype(s_):
            X[col] = s_
            num_cols.append(col)
        elif pd.api.types.is_datetime64_any_dtype(s_):
            X[col] = (s_ - s_.min()).dt.days            # dates as day numbers
            num_cols.append(col)
        else:
            distinct = s_.nunique()
            if distinct > 0.5 * len(s_) or distinct > 50:
                skipped.append(f"{col} ({'an ID or free text' if distinct > 0.5 * len(s_) else f'{distinct} categories'})")
                continue
            X[col] = s_.astype(str).where(s_.notna(), None)
            cat_cols.append(col)
    if not num_cols and not cat_cols:
        return "None of the other columns can be used as inputs."
    y = data[target]
    if task == "auto":
        numeric = pd.api.types.is_numeric_dtype(y) and not pd.api.types.is_bool_dtype(y)
        task = "regression" if numeric and y.nunique() > 20 else "classification"
    if task == "classification":
        y = y.astype(str)
    prep = ColumnTransformer([
        ("num", Pipeline([("fill", SimpleImputer(strategy="median")),
                          ("scale", StandardScaler())]), num_cols),
        ("cat", Pipeline([("fill", SimpleImputer(strategy="most_frequent")),
                          ("onehot", OneHotEncoder(handle_unknown="ignore"))]), cat_cols),
    ])
    counts = y.value_counts()
    stratify = y if task == "classification" and counts.min() >= 2 else None
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=0,
                                              stratify=stratify)
    if task == "classification":
        models = {"Random forest": RandomForestClassifier(n_estimators=100, n_jobs=-1, random_state=0),
                  "Logistic regression": LogisticRegression(max_iter=2000)}
    else:
        models = {"Random forest": RandomForestRegressor(n_estimators=100, n_jobs=-1, random_state=0),
                  "Ridge regression": Ridge()}
    results, fitted = [], {}
    for name, model in models.items():
        pipe = Pipeline([("prep", prep), ("model", model)])
        try:
            pipe.fit(X_tr, y_tr)
        except Exception as e:
            results.append((float("-inf"), f"{name}: couldn't fit ({e})"))
            continue
        pred = pipe.predict(X_te)
        fitted[name] = pipe
        if task == "classification":
            acc = accuracy_score(y_te, pred)
            results.append((acc, f"{name}: accuracy {acc:.2f}, F1 {f1_score(y_te, pred, average='macro'):.2f}"))
        else:
            r2 = r2_score(y_te, pred)
            rmse = float(np.sqrt(np.mean((np.asarray(y_te, float) - pred) ** 2)))
            results.append((r2, f"{name}: R squared {r2:.2f}, typical error (MAE) "
                                f"{_fmt(mean_absolute_error(y_te, pred))}, RMSE {_fmt(rmse)}"))
    if not fitted:
        return "Couldn't fit a model: " + "; ".join(r for _, r in results)
    results.sort(reverse=True)
    if task == "classification":
        base = f"always guessing the most common class ({counts.idxmax()}) scores {counts.max() / len(y):.2f}"
    else:
        base = f"always guessing the average would be off by {_fmt((y_te - y_tr.mean()).abs().mean())} on average"
    lines = [f"Predicting {target} ({task}) from {len(num_cols) + len(cat_cols)} columns, "
             f"{len(data):,} rows{' (a random sample)' if sampled else ''}, tested on a held-out 20%.",
             *[r for _, r in results], f"For comparison, {base}."]
    rf = fitted.get("Random forest")
    if rf is not None:
        imp = rf.named_steps["model"].feature_importances_
        owners = list(num_cols)
        if cat_cols:
            enc = rf.named_steps["prep"].named_transformers_["cat"].named_steps["onehot"]
            for col, cats in zip(cat_cols, enc.categories_):
                owners.extend([col] * len(cats))
        totals: dict[str, float] = {}
        for owner, v in zip(owners, imp):
            totals[owner] = totals.get(owner, 0.0) + float(v)
        top = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:5]
        lines.append("Columns that matter most: " + ", ".join(f"{k} {v:.2f}" for k, v in top) + ".")
    if skipped:
        lines.append("Not used: " + ", ".join(skipped) + ".")
    lines.append(f"(took {time.perf_counter() - started:.1f} s)")
    return "\n".join(lines)


def _warm_up() -> None:
    """Import the heavy libraries a little after start-up (not during it:
    the voice and Whisper are loading then)."""
    time.sleep(15)
    try:
        import pandas  # noqa: F401
        import matplotlib.figure  # noqa: F401
        import sklearn.ensemble  # noqa: F401
        import sklearn.linear_model  # noqa: F401
        import sklearn.compose  # noqa: F401
    except Exception:
        pass


_panel = lambda *_a: False      # a panel in JARVIS's window, when that's open


def register(reg) -> None:
    global _panel
    _panel = reg.show
    reg.add("inspect_data",
            "Look inside a data file (CSV, Excel, JSON, Parquet): rows, columns, "
            "types, missing values, summary statistics, top categories, strongest "
            "correlations, first rows. Use first for any question about a dataset: "
            "'what's in sales.csv', 'summarise this spreadsheet'.",
            obj({"path": s("The file's full path."),
                 "sheet": s("Excel sheet name, if not the first.")}, ["path"]),
            inspect_data)
    reg.add("chart_data",
            "Draw a chart from columns of a data file, show it on screen and save it "
            "as a picture (which can go into a document). Use for 'plot revenue by "
            "month', 'histogram of ages', 'compare A and B'.",
            obj({"path": s("The file's full path."),
                 "y": s("Column(s) to plot, comma-separated."),
                 "x": s("Column for the x axis or the groups (blank: row order)."),
                 "kind": s("Chart type.", ["line", "bar", "scatter", "hist", "pie"]),
                 "aggregate": s("How to combine rows with the same x (default: sum "
                                "for bar and pie, mean for line).",
                                ["sum", "mean", "median", "count", "max", "min"]),
                 "title": s("Chart title."),
                 "sheet": s("Excel sheet name, if not the first."),
                 "show": boolean("Show it on screen (default true).")}, ["path", "y"]),
            chart_data)
    reg.add("quick_model",
            "Train quick baseline machine-learning models on a data file to predict "
            "one column from the others, and report accuracy (or R squared and "
            "error), a naive baseline to compare with, and which columns matter "
            "most. Use for 'can we predict churn', 'what drives price', 'build a "
            "quick model'. Takes a few seconds.",
            obj({"path": s("The file's full path."),
                 "target": s("The column to predict."),
                 "features": s("Input columns, comma-separated (blank: all others)."),
                 "task": s("auto decides from the target column.",
                           ["auto", "classification", "regression"]),
                 "sheet": s("Excel sheet name, if not the first.")}, ["path", "target"]),
            quick_model)
    threading.Thread(target=_warm_up, daemon=True, name="data-science-warm-up").start()
