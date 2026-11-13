"""Points stop at the weekly target; work after that pays by the clock.

From 2026-11-12 a kid's LEDPOINTS stop growing once their effective score
(banked points + HA's carry-in for a short week) reaches the target. Every job
approved after that pays by the sheet's new "Time" column at PAY_PER_HOUR, per
kid, instead of the old $1-a-point-over-100 leader-only payout. The job that
crosses the line still counts as points.
"""
import io

P = 'cozi_proxy/server.py'
s = io.open(P, encoding='utf-8').read()


def rep(old, new):
    global s
    assert s.count(old) == 1, 'not unique: ' + old[:70]
    s = s.replace(old, new, 1)


# ---- 1. sheet: read the Time column
rep('''                            "room": val(row, "room").strip(),
                            "assigned_to": _person(val(row, "assigned"))}
    return out, ""''', '''                            "room": val(row, "room").strip(),
                            "minutes": _minutes(val(row, "minutes")),
                            "assigned_to": _person(val(row, "assigned"))}
    return out, ""''')

rep('''    claim("points", "point", "pts", "value", "worth")
    claim("kind",''', '''    claim("minutes", "minute", "time", "duration", "hour")
    claim("points", "point", "pts", "value", "worth")
    claim("kind",''')

# ---- 2. reconcile: keep minutes on the chore. Cozi rows carry none, so only a
# sheet row (which always has the key, 0 when blank) may set it.
rep('''                if e.get("room"):
                    c["room"] = e["room"]''', '''                if e.get("room"):
                    c["room"] = e["room"]
                if "minutes" in e:
                    c["minutes"] = e["minutes"]''')
rep('''                      "room": e.get("room", ""),
                      "frequency": e.get("frequency") or DEFAULT_FREQ,''', '''                      "room": e.get("room", ""),
                      "minutes": e.get("minutes", 0),
                      "frequency": e.get("frequency") or DEFAULT_FREQ,''')

# ---- 3. dashboard add / edit / one-off can carry minutes too
rep('''    room: str = ""

class ChoreEdit(BaseModel):''', '''    room: str = ""
    minutes: int = 0

class ChoreEdit(BaseModel):''')
rep('''    room: str | None = None

class ChoreId(BaseModel):''', '''    room: str | None = None
    minutes: int | None = None

class ChoreId(BaseModel):''')
rep('''                            "room": (req.room or "").strip(),
                            "last_done": None, "posted": True,
                            "done_by": None, "source": "dashboard"})''', '''                            "room": (req.room or "").strip(),
                            "minutes": max(0, int(req.minutes or 0)),
                            "last_done": None, "posted": True,
                            "done_by": None, "source": "dashboard"})''')
rep('''                if req.room is not None:
                    c["room"] = req.room.strip()
        _chores_write(d)''', '''                if req.room is not None:
                    c["room"] = req.room.strip()
                if req.minutes is not None:
                    c["minutes"] = max(0, int(req.minutes))
        _chores_write(d)''')
rep('''    points: int = 0
    kid: str                     # ian, evan or parent''', '''    points: int = 0
    minutes: int = 0             # what it pays once the kid is past the target
    kid: str                     # ian, evan or parent''')
rep('''    points = int(req.points)
    async with _chores_lock:
        d = _chores_read()
        cid = d.get("next_id", 1)
        d["next_id"] = cid + 1
        clid = d.get("next_claim", 1)''', '''    points = int(req.points)
    minutes = max(0, int(req.minutes or 0))
    async with _chores_lock:
        d = _chores_read()
        cid = d.get("next_id", 1)
        d["next_id"] = cid + 1
        clid = d.get("next_claim", 1)''')
rep('''            "id": clid, "chore_id": cid, "name": name, "points": points,
            "kid": kid, "state": "approved", "description": desc,''', '''            "id": clid, "chore_id": cid, "name": name, "points": points,
            "minutes": minutes,
            "kid": kid, "state": "approved", "description": desc,''')
rep('''             "points": int(req.points), "description": (req.description or "").strip(),
             "kind": "required", "frequency": "once", "assigned_to": kid,''', '''             "points": int(req.points), "description": (req.description or "").strip(),
             "minutes": max(0, int(req.minutes or 0)),
             "kind": "required", "frequency": "once", "assigned_to": kid,''')

# ---- 4. a claim remembers the job's minutes as they were when it was taken
rep('''            "points": int(target.get("points", 0)), "kid": kid, "state": "queued",''',
    '''            "points": int(target.get("points", 0)),
            "minutes": int(target.get("minutes") or 0), "kid": kid, "state": "queued",''')

# ---- 5. the earnings model
rep('''def _roll_week(d, on=None):''', r'''# ---------------------------------------------------------------- pay after 100
PAY_PER_HOUR = 25.0
CARRY = {"ian": 0, "evan": 0}     # HA's input_number.<kid>_carry, cached
_CARRY_AT = [0.0]


def _minutes(v):
    """Sheet "Time" cell -> whole minutes: 20, "20 min", "1.5 hr", "1:15"."""
    t = str(v or "").strip().lower()
    if not t:
        return 0
    m = re.match(r"^(\d+):(\d{1,2})$", t)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    h = re.search(r"(\d+(?:\.\d+)?)\s*h", t)          # 1.5 hr, 2 hours
    mm = re.search(r"(\d+)\s*m", t)                    # 45m, 30 min
    if h or mm:
        return int(round(float(h.group(1)) * 60 if h else 0)) + (int(mm.group(1)) if mm else 0)
    n = re.match(r"^(\d+(?:\.\d+)?)$", t)               # a bare number is minutes
    return int(round(float(n.group(1)))) if n else 0


async def _refresh_carry():
    """The carry-in for a short week lives in HA, which sets it Monday 07:00.
    Read it at most once a minute; keep the last good value if HA is away."""
    import time
    if time.time() - _CARRY_AT[0] < 60:
        return
    _CARRY_AT[0] = time.time()
    for kid in ("ian", "evan"):
        try:
            st = await asyncio.wait_for(_ha_get("/states/input_number.%s_carry" % kid), 3)
            CARRY[kid] = int(float(st.get("state")))
        except Exception:
            pass


def _job_order(cl):
    """Jobs count in the order they were FINISHED, not the order a parent got
    round to approving them, so a Sunday-night batch approval can't reshuffle
    which job crossed 100."""
    return cl.get("done_at") or cl.get("approved_at") or cl.get("queued_at") or ""


def _claim_minutes(cl, chores):
    if cl.get("minutes") is not None:
        return int(cl.get("minutes") or 0)
    return int((chores.get(cl.get("chore_id")) or {}).get("minutes") or 0)


def _earnings(d, carry=None):
    """Per kid: points counted toward the target, then minutes and pay after it.

    Effective score = carry-in + casino net + approved job points, walked in
    finish order. While it is under the target a job adds its points; the job
    that reaches the target still counts as points. Every job after that adds
    its minutes instead, paid at PAY_PER_HOUR. Points shown never exceed what
    takes the kid to the target."""
    target = int(d.get("target", 100))
    carry = CARRY if carry is None else carry
    chores = {c["id"]: c for c in d.get("chores", [])}
    out = {}
    for kid in ("ian", "evan"):
        c0 = int(carry.get(kid, 0) or 0)
        casino = sum(int(e.get("points", 0)) for e in d.get("log", {}).get(kid, [])
                     if e.get("kind") == "gamble")
        run, pts, mins = c0 + casino, casino, 0
        paid, unpriced, crossed_on = [], [], None
        for cl in sorted(_claims_for(d, kid=kid, state="approved"), key=_job_order):
            if run < target:
                p = int(cl.get("points", 0))
                run += p
                pts += p
                if run >= target:
                    crossed_on = _job_order(cl)
                continue
            m = _claim_minutes(cl, chores)
            mins += m
            paid.append(cl["id"])
            if not m:
                unpriced.append(cl["id"])
        capped = run >= target
        if capped:
            pts = target - c0            # the overshoot on the crossing job is dropped
        out[kid] = {"points": pts, "carry": c0, "effective": c0 + pts,
                    "capped": capped, "crossed_on": crossed_on,
                    "minutes": mins, "pay": round(mins * PAY_PER_HOUR / 60.0, 2),
                    "paid_claims": paid, "unpriced_claims": unpriced}
    return out


def _totals(d, earn=None):
    """Weekly points per person. Kids stop at the target; parents just add up."""
    earn = earn or _earnings(d)
    t = {k: sum(int(e.get("points", 0)) for e in v) for k, v in d["log"].items()}
    for kid in ("ian", "evan"):
        t[kid] = earn[kid]["points"]
    return t


def _roll_week(d, on=None):''')

# ---- 6. history keeps the week's minutes and pay
rep('''    if done or unapproved:
        d.setdefault("history", []).append({
            "week_start": d.get("week_start"),
            "closed": on.isoformat(),
            "totals": {k: sum(int(e.get("points", 0)) for e in v) for k, v in d["log"].items()},
            "completed": [_claim_record(c) for c in done],''', '''    if done or unapproved:
        earn = _earnings(d)
        paid = {i for k in earn for i in earn[k]["paid_claims"]}
        chores = {c["id"]: c for c in d.get("chores", [])}
        completed = []
        for c in done:
            rec = _claim_record(c)
            rec["minutes"] = _claim_minutes(c, chores)   # older claims never stored it
            if c.get("id") in paid:
                rec["paid_minutes"] = True
            completed.append(rec)
        d.setdefault("history", []).append({
            "week_start": d.get("week_start"),
            "closed": on.isoformat(),
            "totals": _totals(d, earn),
            "earnings": {k: {f: v[f] for f in ("points", "carry", "effective", "capped",
                                                "minutes", "pay")}
                         for k, v in earn.items()},
            "pay_per_hour": PAY_PER_HOUR,
            "completed": completed,''')
rep('''    rec = {"name": c["name"], "by": c["kid"], "points": c.get("points", 0),
           "chore_id": c.get("chore_id"), "claim_id": c.get("id")}''', '''    rec = {"name": c["name"], "by": c["kid"], "points": c.get("points", 0),
           "minutes": int(c.get("minutes") or 0),
           "chore_id": c.get("chore_id"), "claim_id": c.get("id")}''')

# ---- 7. GET /chores reports the capped totals and the pay
rep('''    d = _chores_read()
    totals = {k: sum(int(e.get("points", 0)) for e in v) for k, v in d["log"].items()}
    chores = [_decorate(c) for c in d["chores"]]
    out = {"target": d.get("target", 100), "chores": chores, "log": d["log"],
           "totals": totals, "claims": d.get("claims", []),''', '''    await _refresh_carry()
    d = _chores_read()
    earn = _earnings(d)
    totals = _totals(d, earn)
    chores = [_decorate(c) for c in d["chores"]]
    out = {"target": d.get("target", 100), "chores": chores, "log": d["log"],
           "totals": totals, "earnings": earn, "pay_per_hour": PAY_PER_HOUR,
           "claims": d.get("claims", []),''')

# ---- 8. casino: stakes come out of the capped points, and closes at the target
# (Mines and Blackjack are demo-only and 403 before touching points.)
rep('''        d.setdefault("log", {}).setdefault(kid, [])
        total = sum(int(e.get("points", 0)) for e in d["log"][kid])
        if wager > total:
            raise HTTPException(status_code=409,
                                detail="You only have %d point%s to bet."
                                       % (total, "" if total == 1 else "s"))
        win = random.random() < GAMBLE_WIN_ODDS''', '''        d.setdefault("log", {}).setdefault(kid, [])
        e = _earnings(d)[kid]
        if e["capped"]:
            raise HTTPException(status_code=409,
                                detail="You already hit %d this week. Points are locked; "
                                       "jobs pay cash now." % int(d.get("target", 100)))
        total = e["points"]
        if wager > total:
            raise HTTPException(status_code=409,
                                detail="You only have %d point%s to bet."
                                       % (total, "" if total == 1 else "s"))
        win = random.random() < GAMBLE_WIN_ODDS''')

io.open(P, 'w', encoding='utf-8', newline='').write(s)
print('patched')
