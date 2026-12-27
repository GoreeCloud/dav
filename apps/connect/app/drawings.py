# SPDX-License-Identifier: GPL-3.0-only
"""Makes the Android drawings, colors and widget layouts from the approved shapes.

Run it in apps/connect/app: python3 drawings.py src/main/res
"""
import math, pathlib, sys
R = pathlib.Path(sys.argv[1])
H = '<?xml version="1.0" encoding="utf-8"?>\n<!-- SPDX-License-Identifier: GPL-3.0-only -->\n'; NS = 'xmlns:android="http://schemas.android.com/apk/res/android"'
def put(name, text): f = R / name; f.parent.mkdir(parents=True, exist_ok=True); f.write_text(H + text.strip() + "\n")
n = lambda v: f"{v:.3f}".rstrip("0").rstrip(".")
def rr(x, y, w, h, r, turn=0, px=0, py=0, back=False):
    """A rounded box, turned around a point. back: drawn the other way round, which makes a hole."""
    a = math.radians(turn)
    def p(u, v): u -= px; v -= py; return f"{n(px + u * math.cos(a) - v * math.sin(a))} {n(py + u * math.sin(a) + v * math.cos(a))}"
    c = [(x + r, y), (x + w - r, y), (x + w, y + r), (x + w, y + h - r), (x + w - r, y + h), (x + r, y + h), (x, y + h - r), (x, y + r)]
    if back: c = [c[0]] + c[:0:-1]; return f"M{p(*c[0])}" + "".join(f"A{n(r)} {n(r)} 0 0 0 {p(*c[i])}L{p(*c[(i + 1) % 8])}" for i in (1, 3, 5, 7)) + "Z"
    return f"M{p(*c[0])}" + "".join(f"L{p(*c[i])}A{n(r)} {n(r)} 0 0 1 {p(*c[(i + 1) % 8])}" for i in (1, 3, 5, 7)) + "Z"
circle = lambda x, y, r: f"M{n(x - r)} {n(y)}A{n(r)} {n(r)} 0 1 1 {n(x + r)} {n(y)}A{n(r)} {n(r)} 0 1 1 {n(x - r)} {n(y)}Z"
def fill(d, c, more=""): return f'<path android:pathData="{d}" android:fillColor="{c}"{more} />'
def line(d, c, w, more=""): return f'<path android:pathData="{d}" android:strokeColor="{c}" android:strokeWidth="{n(w)}" android:strokeLineCap="round" android:strokeLineJoin="round"{more} />'
def group(body, **k): return "<group " + " ".join(f'android:{a}="{n(v)}"' for a, v in k.items()) + ">\n" + body + "\n</group>"
SH = "M72 72V70C72 65 77 63.8 82 63.8C87 63.8 92 65 92 70V72Z"
TOP = "M42.65 41H61.35A7.65 7.65 0 0 1 69 48.65V{0}H35V48.65A7.65 7.65 0 0 1 42.65 41Z"
TIPS = ("M70.99 109.71L84.84 115.59L76.87 95.86Z", "M57.01 18.29L43.16 12.41L51.13 32.14Z")
def ring(c):
    return "\n".join([line("M86.5 25.03A45 45 0 0 1 80.86 105.72", c, 8), line("M41.5 102.97A45 45 0 0 1 47.14 22.28", c, 8)] + [line(t, c, 4, f' android:fillColor="{c}"') for t in TIPS])
def cards(cut, C="@color/icon_ring", F="@color/icon_face", P="#FFFFD21F", B="#FF141414", W="#FFFFFFFF"):
    # C: the card and the top of the page. F: the face on the card. P: the page. B: its days. W: the marked day.
    a = group("\n".join([fill(rr(62, 42, 32, 42, 7), C), fill(circle(82, 56, 5), F), fill(SH, F)]), rotation=11, pivotX=76, pivotY=64)
    b = group("\n".join([fill(rr(30.5, 36.5, 43, 56, 11.65), cut), fill(rr(35, 41, 34, 47, 7.65), P), fill(TOP.format("54.16"), C)] +
              [fill(rr(x, y, 9.18, 9.18, 2.66), c) for x, y, c in ((40.21, 59.32, B), (54.61, 59.32, B), (40.21, 73.66, B), (54.61, 73.66, W))]), rotation=-9, pivotX=54, pivotY=66)
    return a + "\n" + b
def mono(c="#FF000000"):
    # Everything outside the page: a large box one way, the page the other way round.
    clip = f'<clip-path android:pathData="M0 0H128V128H0Z{rr(30.5, 36.5, 43, 56, 11.65, -9, 54, 66, True)}" />'
    card = group(fill(rr(62, 42, 32, 42, 7) + circle(82, 56, 5) + SH, c, ' android:fillType="evenOdd"'), rotation=11, pivotX=76, pivotY=64)
    page = group("\n".join([line(rr(37, 43, 30, 43, 5.8), c, 4), fill(TOP.format("55"), c)] + [fill(rr(x, y, 7.4, 7.4, 2.2), c) for x in (42, 54.6) for y in (60.5, 72.8)]), rotation=-9, pivotX=54, pivotY=66)
    return ring(c) + f"\n<group>\n{clip}\n{card}\n</group>\n" + page
def vector(size, view, body, more=""): return f'<vector {NS}\n    android:width="{size}dp" android:height="{size}dp" android:viewportWidth="{n(view)}" android:viewportHeight="{n(view)}"{more}>\n{body}\n</vector>'
k = 72 / 92 * 100 / 128          # the size in a round tile of the approved drawing
at = dict(translateX=54 - 64 * k, translateY=54 - 64 * k, scaleX=k, scaleY=k)
put("drawable/connect_foreground.xml", vector(108, 108, group(ring("@color/icon_ring") + "\n" + cards("@color/icon_tile"), **at)))
put("drawable/connect_monochrome.xml", vector(108, 108, group(mono(), **at)))
put("drawable/connect_status.xml", vector(24, 112, group(mono("#FFFFFFFF"), translateX=-8, translateY=-8)))
put("mipmap-anydpi/ic_launcher.xml", f'<adaptive-icon {NS}>\n    <background android:drawable="@color/icon_tile" />\n    <foreground android:drawable="@drawable/connect_foreground" />\n    <monochrome android:drawable="@drawable/connect_monochrome" />\n</adaptive-icon>')
put("drawable/widget_art.xml", vector(67, 120, group(ring("@color/icon_ring") + "\n" + cards("@color/widget_ground"), translateX=-4, translateY=-4)))
put("drawable/widget_sync_icon.xml", vector(26, 24, line("M20 11A8 8 0 0 0 5.5 7.5M4 4V8H8M4 13A8 8 0 0 0 18.5 16.5M20 20V16H16", "@color/widget_on_button", 2.3)))
shape = lambda c, r: f'<shape {NS}>\n    <solid android:color="@color/{c}" />\n    <corners android:radius="{r}dp" />\n</shape>'
put("drawable/widget_ground.xml", shape("widget_ground", 32))
put("drawable/widget_button.xml", f'<ripple {NS} android:color="#33000000">\n    <item><shape android:shape="oval"><solid android:color="@color/widget_button" /></shape></item>\n</ripple>')
colors = lambda d: "<resources>\n" + "\n".join(f'    <color name="{a}">{b}</color>' for a, b in d.items()) + "\n</resources>"
put("values/colors.xml", colors(dict(brand="#141414", page="#FFFFFF", icon_tile="#FFFFFF", icon_ring="#141414", icon_face="#FFFFFF", widget_ground="#FFFFFF", widget_text="#141414", widget_soft="#5F5F5B", widget_button="#FFD21F", widget_on_button="#141414")))
put("values-night/colors.xml", colors(dict(brand="#F5F5F2", page="#101010", icon_tile="#141414", icon_ring="#FFFFFF", icon_face="#141414", widget_ground="#1C1C1A", widget_text="#F5F5F2", widget_soft="#ADADA8", widget_button="#FFD21F", widget_on_button="#141414")))
style = lambda p: f'<resources>\n    <style name="Theme.Connect" parent="{p}">\n        <item name="android:windowBackground">@color/page</item>\n    </style>\n</resources>'
put("values/themes.xml", style("android:Theme.Material.Light.NoActionBar")); put("values-night/themes.xml", style("android:Theme.Material.NoActionBar"))
put("values/strings.xml", '<resources>\n    <string name="app_name">DAV Connect</string>\n    <string name="widget_state">State</string>\n    <string name="widget_state_about">Whether your calendar and contacts are up to date</string>\n    <string name="widget_sync">State and sync</string>\n    <string name="widget_sync_about">What came and went today, and a button to sync now</string>\n    <string name="example_title">Up to date</string>\n    <string name="example_ago">2 min ago</string>\n    <string name="example_today">3 events and 1 contact today</string>\n</resources>')
def text(i, size, color, bold, example): return f'<TextView {i} android:layout_width="match_parent" android:layout_height="wrap_content" android:ellipsize="end" android:maxLines="2" android:text="{example}" android:textColor="@color/{color}" android:textSize="{size}sp"{" android:textStyle=\"bold\"" if bold else ""} />'
def small(ex): return f'''<LinearLayout {NS} android:id="@android:id/background" android:layout_width="match_parent" android:layout_height="match_parent" android:background="@drawable/widget_ground" android:gravity="bottom" android:orientation="vertical" android:padding="15dp">
    <ImageView android:layout_width="67dp" android:layout_height="0dp" android:layout_weight="1" android:contentDescription="@null" android:scaleType="fitStart" android:src="@drawable/widget_art" />
    {text('android:id="@+id/title" android:layout_marginTop="6dp"', 18, "widget_text", True, "@string/example_title" if ex else "")}
    {text('android:id="@+id/detail"', 13, "widget_soft", False, "@string/example_ago" if ex else "")}
</LinearLayout>'''
def wide(ex): return f'''<LinearLayout {NS} android:id="@android:id/background" android:layout_width="match_parent" android:layout_height="match_parent" android:background="@drawable/widget_ground" android:gravity="center_vertical" android:orientation="horizontal" android:paddingStart="20dp" android:paddingTop="10dp" android:paddingEnd="17dp" android:paddingBottom="10dp">
    <LinearLayout android:layout_width="0dp" android:layout_height="wrap_content" android:layout_weight="1" android:orientation="vertical">
        {text('android:id="@+id/title"', 20, "widget_text", True, "@string/example_title" if ex else "")}
        {text('android:id="@+id/detail"', 14, "widget_soft", False, "@string/example_today" if ex else "")}
    </LinearLayout>
    <ImageButton android:id="@+id/button" android:layout_width="50dp" android:layout_height="50dp" android:layout_marginStart="12dp" android:background="@drawable/widget_button" android:contentDescription="@null" android:scaleType="center" android:src="@drawable/widget_sync_icon" />
</LinearLayout>'''
for name, f in (("state", small), ("sync", wide)): put(f"layout/widget_{name}.xml", f(False)); put(f"layout/widget_{name}_example.xml", f(True))
info = lambda name, w, h, cw, ch, rw, rh: f'<appwidget-provider {NS}\n    android:description="@string/widget_{name}_about"\n    android:initialLayout="@layout/widget_{name}"\n    android:minWidth="{w}dp" android:minHeight="{h}dp"\n    android:minResizeWidth="{rw}dp" android:minResizeHeight="{rh}dp"\n    android:previewImage="@drawable/widget_art"\n    android:previewLayout="@layout/widget_{name}_example"\n    android:resizeMode="horizontal|vertical"\n    android:targetCellWidth="{cw}" android:targetCellHeight="{ch}"\n    android:updatePeriodMillis="1800000"\n    android:widgetCategory="home_screen" />'
put("xml/widget_state.xml", info("state", 110, 110, 2, 2, 110, 110)); put("xml/widget_sync.xml", info("sync", 250, 56, 4, 1, 180, 56))
ex = "".join(f'<exclude domain="{d}" />' for d in ("root", "file", "database", "sharedpref", "external"))
put("xml/no_backup.xml", f"<data-extraction-rules>\n    <!-- A new phone signs in by itself and gets everything from the server. -->\n    <cloud-backup>{ex}</cloud-backup>\n    <device-transfer>{ex}</device-transfer>\n</data-extraction-rules>")
put("xml/network_security.xml", '<network-security-config>\n    <base-config cleartextTrafficPermitted="false" />\n</network-security-config>')
print("ok")
