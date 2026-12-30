"""Pure calculations for the training log, trends and daily PDF."""
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas


def manual_set(day, exercise, reps, kg):
    return dict(id=uuid4().hex, date=day+"T12:00:00", exercise=exercise, mode="Manual",
                side="—", kg=kg, total=reps, correct=0, flagged=0, score=None,
                seconds=0, tracking=None, issues={}, reps=[])


def daily_stats(rows):
    # Manual sets contribute to volume, never to camera-based form scores.
    measured = [r for r in rows if r["mode"] != "Manual"]
    checked = sum(r["total"] for r in measured)
    passed = sum(r["correct"] for r in measured)
    return {"Sets":len(rows), "Reps":sum(r["total"] for r in rows),
            "Volume (kg)":round(sum(r.get("kg",0)*r["total"] for r in rows), 2),
            "Top load (kg)":max((r.get("kg",0) for r in rows), default=0),
            "Form (%)":round(100*passed/checked) if checked else None}


def by_day(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row["date"][:10], []).append(row)
    return {day:daily_stats(groups[day]) for day in sorted(groups)}


def progress(item, rows):
    matches = [r for r in rows if r["exercise"] == item["exercise"] and r["total"]]
    return min(len(matches), item["sets"])


def day_report(day, rows, plan, name):
    selected = [r for r in rows if r["date"][:10] == day]
    stats = daily_stats(selected)
    totals = by_day(rows)
    stream = BytesIO()
    pdf = Canvas(stream, pagesize=A4)
    pdf.setTitle("LeoGIR | Grind It Right | Training log | " + day)
    width, height = A4
    white, gray, red = "#f6f4ef", "#b6b6c0", "#ff4055"
    icon = str(Path(__file__).parent/"static/axis-192.png")

    def rect(x, y, w, h, color):
        pdf.setFillColor(HexColor(color))
        pdf.rect(x, height-y-h, w, h, fill=1, stroke=0)

    def text(x, y, label, size=10, color=white, font="Helvetica", right=False):
        pdf.setFillColor(HexColor(color))
        pdf.setFont(font, size)
        draw = pdf.drawRightString if right else pdf.drawString
        draw(x, height-y, str(label))

    def page():
        rect(0,0,width,height,"#0d0d10")
        rect(0,0,width,5,red)
        pdf.drawImage(icon, 32, height-74, 54, 54, mask='auto')
        text(96,47,"LeoGIR",24,white,"Times-Bold")
        text(96,64,"GRIND IT RIGHT",9,red,"Helvetica-Bold")
        text(558,44,day,12,white,"Helvetica-Bold",True)
        text(558,60,name,10,gray,right=True)
        rect(36,792,522,1,"#333339")
        text(36,813,"LeoGIR    /    TRAINING LOG",9,gray)
        text(558,813,f"{pdf.getPageNumber():02d}",10,white,right=True)

    page()
    text(36,113,"Session report",31,white,"Times-Bold")
    for i, key in enumerate(["Sets","Reps","Volume (kg)","Form (%)"]):
        x = 36+i*132
        rect(x,134,126,68,"#202025")
        text(x+10,154,key.upper(),8,gray,"Helvetica-Bold")
        value = stats[key]
        text(x+10,187,"—" if value is None else f"{value:g}",20 if len(str(value))<9 else 15)
    text(36,239,"Seven-day volume",18,white,"Times-Bold")
    text(558,238,"EXTERNAL LOAD  /  KG",8,gray,right=True)
    end = date.fromisoformat(day)
    days = [str(end-timedelta(days=i)) for i in reversed(range(7))]
    volumes = [totals.get(d,{}).get("Volume (kg)",0) for d in days]
    peak = max(volumes) or 1
    for i, (d, v) in enumerate(zip(days,volumes)):
        x = 47+i*75
        bar = max(1, 63*v/peak)
        rect(x,337-bar,47,bar,red if d==day else "#62626d")
        text(x,330-bar,f"{v:g}",9)
        text(x,353,d[5:],9,gray)
    text(36,379,"Volume = external kg × logged reps. Only camera-scored attempts contribute to form.",9,gray)
    y = 411
    sections = [
        ("Logged sets", ["Exercise","Source","Reps","Load","Form"],
         [[r["exercise"], r["mode"], r["total"], f"{r.get('kg',0):g} kg",
           "—" if r["score"] is None else str(r["score"])+"%"] for r in selected]),
        ("Session plan", ["Exercise","Sets done","Reps / set","Target","Status"],
         [[p["exercise"],f"{progress(p,selected)} / {p['sets']}", p["reps"],f"{p['kg']:g} kg",
           "Done" if progress(p,selected)==p["sets"] else "Open"] for p in plan])]
    for title, labels, table in sections:
        if not table:
            continue
        for i, values in enumerate(table):
            if y > 750 or (i == 0 and y > 687):
                pdf.showPage()
                page()
                y = 105
            if i == 0 or y == 105:
                text(36,y,title,19,white,"Times-Bold")
                y += 12
                rect(36,y,522,24,"#29292e")
                positions = [44,265,349,428,505]
                for x, label in zip(positions, labels):
                    text(x,y+16,label,9,gray,"Helvetica-Bold")
                y += 24
            if i%2 == 0:
                rect(36,y,522,23,"#17171c")
            for x, value in zip(positions,values):
                text(x,y+15,value,9)
            y += 24
        y += 32
    pdf.save()
    return stream.getvalue()
