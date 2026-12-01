import argparse
import json
import math
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

# ---- bảng màu dark đã qua scripts/validate_palette.js (dark, surface #191919) ----
SURFACE = "#191919"
INK = "#efefef"
INK2 = "#9c9c9c"
GRID = "#303030"
AXIS = "#474747"
CRITICAL = "#dc3c3d"
CATEGORICAL = ["#338ced", "#e76624", "#00a888", "#d28e05"]  
PERCENTILE_RAMP = {"p50": "#338ced", "p95": "#00a888", "p99": "#e76624"}
PERCENTILE_STYLE = {"p50": "-", "p95": "-", "p99": "--"}

RATE_INTERVAL = "30s" 


def prom_get(base, path, params):
    url = f"{base}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=30) as r:
        body = json.load(r)
    if body.get("status") != "success":
        raise RuntimeError(f"Prometheus lỗi: {body}")
    return body["data"]["result"]


def query_range(base, expr, start, end, step):
    expr = expr.replace("$__rate_interval", RATE_INTERVAL)
    return prom_get(base, "/api/v1/query_range", {"query": expr, "start": start, "end": end, "step": step})


def legend(fmt, metric):
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: metric.get(m.group(1), ""), fmt)


def to_series(result, fmt):
    out = []
    for s in result:
        xs, ys = [], []
        for ts, v in s["values"]:
            f = float(v)
            xs.append(datetime.fromtimestamp(ts))
            ys.append(f if math.isfinite(f) else float("nan"))
        out.append((legend(fmt, s["metric"]), xs, ys))
    return sorted(out, key=lambda t: t[0])


def fmt_value(unit, v):
    if unit == "reqps":
        return f"{v:.1f}/s"
    if unit == "percentunit":
        return f"{v * 100:.0f}%"
    if unit == "s":
        return f"{v * 1000:.0f} ms" if v < 1 else f"{v:.2f} s"
    return f"{v:g}"


def style_axes(ax, unit, ymax=None):
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=INK2, labelsize=9, length=0)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: fmt_value(unit, v)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax.set_ylim(bottom=0, top=ymax)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prom", default="http://localhost:9090")
    ap.add_argument("--dashboard", default=str(Path(__file__).resolve().parents[1] / "grafana/dashboards/red-dashboard.json"))
    ap.add_argument("--minutes", type=float, default=15)
    ap.add_argument("--end", type=int, default=None, help="epoch giây của mốc cuối cửa sổ (mặc định: bây giờ)")
    ap.add_argument("--step", type=int, default=5)
    ap.add_argument("--out", default="dashboard_red.png")
    a = ap.parse_args()

    dash = json.load(open(a.dashboard, encoding="utf-8"))
    end = a.end if a.end is not None else int(time.time())
    start = int(end - a.minutes * 60)


    alert_expr = dash["annotations"]["list"][0]["expr"]
    firing = query_range(a.prom, alert_expr, start, end, a.step)
    fire_ts = sorted({int(ts) for s in firing for ts, v in s["values"] if float(v) == 1})
    fire_span = (datetime.fromtimestamp(fire_ts[0]), datetime.fromtimestamp(fire_ts[-1])) if fire_ts else None

    route_color = {}

    def color_for(name):
        if name not in route_color:
            if len(route_color) >= len(CATEGORICAL): 
                raise SystemExit(f"quá {len(CATEGORICAL)} route, hãy lọc bớt trong PromQL (gặp thêm: {name})")
            route_color[name] = CATEGORICAL[len(route_color)]
        return route_color[name]

    plt.rcParams["font.family"] = "DejaVu Sans"
    fig, axes = plt.subplots(2, 2, figsize=(17, 9.6), dpi=110)
    fig.patch.set_facecolor(SURFACE)
    fig.subplots_adjust(left=0.06, right=0.93, top=0.84, bottom=0.13, hspace=0.45, wspace=0.28)

    summary = []
    panels = sorted(dash["panels"], key=lambda p: (p["gridPos"]["y"], p["gridPos"]["x"]))
    for p in panels:
        for t in p["targets"]:
            for name, _, _ in to_series(query_range(a.prom, t["expr"], start, end, a.step), t["legendFormat"]):
                if t["legendFormat"].startswith("{{url_rule}}"):
                    color_for(name)

    for ax, p in zip(axes.flat, panels):
        unit = p["fieldConfig"]["defaults"]["unit"]
        ymax = p["fieldConfig"]["defaults"].get("max")
        style_axes(ax, unit, ymax)
        ax.set_xlim(datetime.fromtimestamp(start), datetime.fromtimestamp(end))
        ax.set_title(p["title"], loc="left", color=INK, fontsize=12, fontweight="bold", pad=10)
        series = []
        for t in p["targets"]:
            series += to_series(query_range(a.prom, t["expr"], start, end, a.step), t["legendFormat"])

        peak = 0.0
        for name, xs, ys in series:
            if name in PERCENTILE_RAMP:
                col, ls = PERCENTILE_RAMP[name], PERCENTILE_STYLE[name]
            elif name in route_color:
                col, ls = route_color[name], "-"
            else:
                col, ls = CATEGORICAL[0], "-"
            ax.plot(xs, ys, color=col, linewidth=2, linestyle=ls, label=name, solid_capstyle="round")
            finite = [y for y in ys if math.isfinite(y)]
            if finite:
                peak = max(peak, max(finite))
                if len(series) <= 3 and math.isfinite(ys[-1]):
                    ax.annotate(fmt_value(unit, ys[-1]), (xs[-1], ys[-1]), xytext=(6, 0), textcoords="offset points",
                                color=INK, fontsize=8.5, va="center")
            summary.append((p["title"], name, finite[-1] if finite else None, max(finite) if finite else None))

        if unit == "percentunit":
            thr = p["fieldConfig"]["defaults"]["thresholds"]["steps"][-1]["value"]
            ax.axhline(thr, color=CRITICAL, linewidth=1.5, linestyle=(0, (5, 4)))
            ax.annotate(f"ngưỡng alert {thr * 100:.0f}%", (ax.get_xlim()[0], thr), xytext=(4, 5),
                        textcoords="offset points", color=CRITICAL, fontsize=8.5)
            ax.set_ylim(0, max(0.2, min(1.0, peak * 1.25)))
        else:
            ax.set_ylim(0, peak * 1.2 if peak else 1)

        if fire_span:
            ax.axvspan(*fire_span, color=CRITICAL, alpha=0.10, linewidth=0)

        if len(series) >= 2:
            leg = ax.legend(loc="upper left", fontsize=8.5, frameon=False, labelcolor=INK2, ncol=min(len(series), 4),
                            bbox_to_anchor=(0, -0.10), handlelength=1.6)
            for line in leg.get_lines():
                line.set_linewidth(2.5)

    fig.text(0.06, 0.935, "RED - Order Service", color=INK, fontsize=20, fontweight="bold", va="center")
    span_txt = (f"{datetime.fromtimestamp(start):%H:%M:%S} - {datetime.fromtimestamp(end):%H:%M:%S}  "
                f"({a.minutes:g} phút, bước {a.step}s)")
    fig.text(0.06, 0.895, span_txt, color=INK2, fontsize=10.5, va="center")
    if fire_span:
        badge = f"▲ HighErrorRate: FIRING  {fire_span[0]:%H:%M:%S} - {fire_span[1]:%H:%M:%S}"
        fig.text(0.93, 0.935, badge, color=CRITICAL, fontsize=12, fontweight="bold", ha="right", va="center")
        fig.text(0.93, 0.895, "vùng đỏ nhạt trên các panel = thời gian alert firing", color=INK2, fontsize=9.5,
                 ha="right", va="center")
    else:
        fig.text(0.93, 0.935, "● HighErrorRate: không firing", color="#0aac23", fontsize=12, fontweight="bold",
                 ha="right", va="center")
    fig.text(0.06, 0.022,
             color=INK2, fontsize=8.5, va="center")

    out = Path(a.out)
    fig.savefig(out, facecolor=SURFACE)
    print(f"đã ghi {out} ({out.stat().st_size // 1024} KB)")
    print("tóm tắt (cuối / đỉnh):")
    for title, name, last, peak in summary:
        print(f"  {title[:34]:<34} {name:<26} last={last if last is None else round(last, 4)} peak={peak if peak is None else round(peak, 4)}")
    print("alert firing:", fire_span)


if __name__ == "__main__":
    main()
