"""Local persistence, small read-only coach tools and optional Groq responses."""
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import requests

DB = Path(__file__).with_name("workouts.sqlite3")
CUES = {
    "Fast rep": "Slow down on the return.",
    "Short range": "Short rep. Check your range.",
    "Hip alignment": "Keep your shoulders, hips and knees in line.",
}


def speech_text(text):
    """Read short phrases and pronounce units instead of speaking Markdown."""
    text = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+|[*#_`~]", " ", text)
    text = re.sub(r"(?<=\d)\s*kg\b", " kilograms", text, flags=re.I)
    text = re.sub(r"(?<=\d)\s*s\b", " seconds", text)
    text = text.replace("°", " degrees").replace("%", " percent").replace("×"," times ")
    text = re.sub(r"[•·|]", ". ", text)
    return " ".join(text.split())


def history(save=None):
    with closing(sqlite3.connect(DB)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS workouts (id TEXT PRIMARY KEY, data TEXT)")
        if save:
            db.execute("INSERT OR IGNORE INTO workouts VALUES (?, ?)",
                       (save["id"], json.dumps(save)))
            db.commit()
        rows = db.execute("SELECT data FROM workouts ORDER BY rowid DESC")
        return [json.loads(row[0]) for row in rows]


def local_plans(day=None, items=None):
    with closing(sqlite3.connect(DB)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS plans (day TEXT PRIMARY KEY, items TEXT)")
        if day:
            db.execute("INSERT OR REPLACE INTO plans VALUES (?, ?)", (day, json.dumps(items)))
            db.commit()
        return {d:json.loads(data) for d,data in db.execute("SELECT day,items FROM plans")}


def overview(row):
    return {k: v for k, v in row.items() if k not in ("id", "reps")}


def pace(row):
    times = [rep["seconds"] for rep in row["reps"]]
    if not times:
        return "No completed attempts"
    return {"average_seconds": round(sum(times)/len(times), 2),
            "fastest": min(times), "slowest": max(times)}


def comparison(row, saved):
    for other in sorted(saved, key=lambda r:r["date"], reverse=True):
        if (other["exercise"] == row["exercise"] and other["side"] == row["side"]
                and other["date"] < row["date"]):
            return overview(other)
    return "No earlier matching workout"


def advice(row):
    if row["mode"] == "Manual":
        return "Manual set. Compare reps and weight with your previous session."
    if not row["total"]:
        return "No attempts counted. Check the selected side and begin at the start angle."
    if row["tracking"] < 80:
        return "Tracking was intermittent. Keep the selected joints visible before comparing scores."
    if row["issues"]:
        return CUES[next(iter(row["issues"]))]
    return "All attempts passed the measured checks. Compare your tempo across sets."


def answer(question, row, saved):
    tools = {
        "tempo": ("Rep times in seconds", lambda: pace(row)),
        "previous": ("Compare with the previous matching set", lambda: comparison(row, saved)),
        "form": ("Review flagged movements and cues", lambda: [row["issues"], advice(row)]),
    }
    key = os.getenv("GROQ_API_KEY")
    if not key:
        query = question.lower()
        tool = "form"
        if any(word in query for word in ("speed", "time", "tempo", "pace", "fast")):
            tool = "tempo"
        elif any(word in query for word in ("previous", "compare", "progress", "last")):
            tool = "previous"
        result = tools[tool][1]()
        if tool == "form":
            result = advice(row)
        elif isinstance(result, dict):
            result = " · ".join(f"{k.replace('_',' ')} {v}" for k,v in result.items())
        if row["mode"] == "Manual":
            return f"{row['total']} reps at {row['kg']:g} kg. {result}"
        return f"Local feedback · {row['correct']} of {row['total']} passed. {result}"

    messages = [
        {"role": "system", "content": "You are LeoGIR, the training coach. Leo represents the lion and GIR stands for Grind It Right. Give concise workout feedback using the selected stats. Use up to four short spoken sentences, plain language, no Markdown or tables. "
         "Use tools for details. Do not diagnose or claim safety. Mention tracking limits. "
         "Never invent measurements. Selected set: " + json.dumps(overview(row))},
        {"role": "user", "content": question},
    ]
    definitions = [{"type": "function", "function": {"name": name, "description": description,
                    "parameters": {"type": "object", "properties": {}}}}
                   for name, (description, _) in tools.items()]
    for attempt in range(2):
        body = dict(model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
                    messages=messages, max_completion_tokens=1024)
        if attempt == 0:
            body["tools"] = definitions
        response = requests.post("https://api.groq.com/openai/v1/chat/completions",
                                 headers={"Authorization": "Bearer " + key}, json=body, timeout=(5, 25))
        response.raise_for_status()
        message = response.json()["choices"][0]["message"]
        if not message.get("tool_calls"):
            return message["content"] or advice(row)
        messages.append(dict(role="assistant", content=message.get("content"), tool_calls=message["tool_calls"]))
        for call in message["tool_calls"]:
            name = call["function"]["name"]
            result = tools[name][1]()
            messages.append(dict(role="tool", tool_call_id=call["id"], content=json.dumps(result)))
    return advice(row)


def speak(text, cancel, preference="Auto"):
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        flags = 17  # Async plain text.
        if preference in ("Male", "Female"):
            # Prefer installed voices over pitch adjustments.
            matches = voice.GetVoices("Gender=" + preference, "Language=409")
            if matches.Count:
                voice.Voice = matches.Item(0)
            else:
                from xml.sax.saxutils import escape
                pitch = -5 if preference == "Male" else 3
                text = f'<pitch middle="{pitch}">{escape(text)}</pitch>'
                flags = 9  # Async SAPI XML with escaped speech text.
        voice.Rate = -1
        voice.Volume = 100
        if not cancel.is_set():
            voice.Speak(text, flags)
            while not voice.WaitUntilDone(60):
                if cancel.is_set():
                    voice.Speak("", 3)  # Purge pending audio on this voice only.
                    break
        del voice
    finally:
        pythoncom.CoUninitialize()
