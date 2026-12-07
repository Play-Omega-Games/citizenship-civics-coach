"""Citizenship Civics Coach engine: test version, Leitner drills, mock tests, readiness numbers
and live lookups for answers that change. Standard library only. Data paths are relative to the repo root.

    python3 scripts/civics.py version --filed 2025-09-30            # which test applies (or --not-filed)
    python3 scripts/civics.py deck --version 2025 [--senior]
    python3 scripts/civics.py init --version 2025 [--senior] --daily 10 --start 2026-11-25 [--interview 2027-02-10] [--state OH] [--district 3] --out state/progress.json
    python3 scripts/civics.py set-local --progress state/progress.json --state OH [--district 3]   # state or district added later
    python3 scripts/civics.py today --progress state/progress.json --date 2026-11-25
    python3 scripts/civics.py record --progress state/progress.json --date 2026-11-25 --id 2025-038 --result right|wrong
    python3 scripts/civics.py mock --version 2025 [--senior] --seed <salt>-<date> --progress state/progress.json
    python3 scripts/civics.py mock-score --version 2025 [--senior] --results "RRWRR..."
    python3 scripts/civics.py stats --progress state/progress.json --date 2026-11-25
    python3 scripts/civics.py current federal --version 2025          # live from uscis.gov/citizenship/testupdates
    python3 scripts/civics.py current senators --state OH             # live from senate.gov
    python3 scripts/civics.py current governor --state ohio           # live from usa.gov
    python3 scripts/civics.py current representative --state OH [--district 3]   # live from clerk.house.gov
    python3 scripts/civics.py current capital --state OH                # data/capitals.json (stable)
    python3 scripts/civics.py log-session --progress state/progress.json --date 2026-11-25 --minutes 9 --kind drill
    python3 scripts/civics.py report --progress state/progress.json --date 2026-11-29     # printable report (Markdown)
    python3 scripts/civics.py snapshot --progress state/progress.json      # one line for memory
    python3 scripts/civics.py restore --line "<snapshot>" --salt <salt> --out state/progress.json
    python3 scripts/civics.py mark-delivered --progress state/progress.json --date 2026-11-25   # a drill or mock was sent today
    python3 scripts/civics.py restart --progress state/progress.json --date 2026-12-01 --salt <salt>   # Start over, same test
    python3 scripts/civics.py pause --progress state/progress.json --date 2026-12-03                 # hold the streak
    python3 scripts/civics.py resume --progress state/progress.json --date 2026-12-04
    python3 scripts/civics.py set-interview --profile state/profile.json --date 2027-02-15
    python3 scripts/civics.py set-interview --profile state/profile.json --clear
    python3 scripts/civics.py validate
"""
import argparse
import datetime as dt
import hashlib
import html
import json
import random
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'data' / 'questions.json'
CUTOFF = dt.date(2025, 10, 20)  # N-400 filed on or after this date: 2025 test (uscis.gov/citizenship/testupdates)
RULES = {
    # asked, pass_at, fail_at (officer stops at whichever comes first)
    ('2025', False): {'pool': 128, 'asked': 20, 'pass_at': 12, 'fail_at': 9},
    ('2008', False): {'pool': 100, 'asked': 10, 'pass_at': 6, 'fail_at': 5},
    ('2025', True): {'pool': 20, 'asked': 10, 'pass_at': 6, 'fail_at': 5},
    ('2008', True): {'pool': 20, 'asked': 10, 'pass_at': 6, 'fail_at': 5},
}
BOXES = {1: 1, 2: 2, 3: 4, 4: 8, 5: 16}  # Leitner box -> days until next review
TEST_UPDATES = 'https://www.uscis.gov/citizenship/testupdates'
UA = 'Mozilla/5.0 (compatible; CitizenshipCivicsCoach/1.0)'
STATES = {
    'AL': 'alabama', 'AK': 'alaska', 'AZ': 'arizona', 'AR': 'arkansas', 'CA': 'california', 'CO': 'colorado',
    'CT': 'connecticut', 'DE': 'delaware', 'FL': 'florida', 'GA': 'georgia', 'HI': 'hawaii', 'ID': 'idaho',
    'IL': 'illinois', 'IN': 'indiana', 'IA': 'iowa', 'KS': 'kansas', 'KY': 'kentucky', 'LA': 'louisiana',
    'ME': 'maine', 'MD': 'maryland', 'MA': 'massachusetts', 'MI': 'michigan', 'MN': 'minnesota',
    'MS': 'mississippi', 'MO': 'missouri', 'MT': 'montana', 'NE': 'nebraska', 'NV': 'nevada',
    'NH': 'new-hampshire', 'NJ': 'new-jersey', 'NM': 'new-mexico', 'NY': 'new-york', 'NC': 'north-carolina',
    'ND': 'north-dakota', 'OH': 'ohio', 'OK': 'oklahoma', 'OR': 'oregon', 'PA': 'pennsylvania',
    'RI': 'rhode-island', 'SC': 'south-carolina', 'SD': 'south-dakota', 'TN': 'tennessee', 'TX': 'texas',
    'UT': 'utah', 'VT': 'vermont', 'VA': 'virginia', 'WA': 'washington', 'WV': 'west-virginia',
    'WI': 'wisconsin', 'WY': 'wyoming',
    'DC': 'district-of-columbia', 'PR': 'puerto-rico', 'GU': 'guam', 'VI': 'u-s-virgin-islands',
    'AS': 'american-samoa', 'MP': 'northern-mariana-islands',
}
TERRITORIES = {'PR', 'GU', 'VI', 'AS', 'MP'}


def out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=1))


def load():
    return json.loads(DATA.read_text())


def deck(version, senior=False):
    qs = [q for q in load()['questions'] if q['version'] == version]
    if senior:
        qs = [q for q in qs if q['flags']['senior_65_20']]
    return qs


def rng_for(*parts):
    h = hashlib.sha256('|'.join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def d(s):
    return dt.date.fromisoformat(s)


# ------------------------------------------------------------------ version
def which_version(filed=None):
    if filed is None:
        return {'version': '2025', 'reason': 'Not filed yet. Anyone filing Form N-400 on or after Oct 20, 2025 takes the 2025 test.',
                'source': TEST_UPDATES}
    v = '2025' if d(filed) >= CUTOFF else '2008'
    return {'version': v, 'reason': f'Form N-400 filed {filed}: '
            + ('on or after Oct 20, 2025, so the 2025 test.' if v == '2025' else 'before Oct 20, 2025, so the 2008 test.'),
            'source': TEST_UPDATES}


# ------------------------------------------------------------------ Leitner progress
LOCAL_KEYS = ('senator', 'governor')  # changing answers that need the owner's state
REP_KEY = 'representative'


def state_holds(version, senior, state=None, district=None):
    """Questions to hold back: every state question without a state, the representative question without a district."""
    held = []
    for q in deck(version, senior):
        if q['flags']['state_specific'] and not state:
            held.append(q['id'])
        elif q['current_answer_key'] == REP_KEY and not district:
            held.append(q['id'])
    return held


def init(version, senior, daily, start, interview=None, salt=None, state=None, district=None):
    order = [q['id'] for q in deck(version, senior)]
    rng_for(salt or 'order', version, senior).shuffle(order)
    p = {'version': version, 'senior': senior, 'daily': daily, 'start': start, 'interview': interview,
         'new_order': order, 'cards': {}, 'log': [], 'mocks': [], 'sessions': [],
         'held': state_holds(version, senior, state, district)}
    if state:
        promote_local(p, salt)
    return p


def promote_local(p, salt=None):
    """Put one senator or governor question first in line, so the live lookup shows up in the next set."""
    local = [q['id'] for q in deck(p['version'], p['senior'])
             if q['current_answer_key'] in LOCAL_KEYS and q['id'] not in p['cards'] and q['id'] not in p.get('held', [])]
    if not local:
        return None
    pick = sorted(local)[rng_for(salt or 'local', p['version']).randrange(len(local))]
    p['new_order'].remove(pick)
    p['new_order'].insert(0, pick)
    return pick


def set_local(p, state=None, district=None, salt=None):
    """Owner added or changed state or district after setup: release holds and promote a local question."""
    p['held'] = state_holds(p['version'], p['senior'], state, district)
    return {'held': p['held'], 'promoted': promote_local(p, salt) if state else None}


def due(p, day):
    held = set(p.get('held', []))
    return sorted((cid for cid, c in p['cards'].items() if d(c['due']) <= day and cid not in held),
                  key=lambda cid: (p['cards'][cid]['box'], p['cards'][cid]['due'], cid))


def interview_need(p, day, left):
    """New cards a day needed so every card is introduced at least 14 days before the interview."""
    if not (p.get('interview') and left):
        return 0
    days = (d(p['interview']) - dt.timedelta(days=14) - day).days + 1
    return -(-len(left) // days) if days > 0 else len(left)


def today(p, day):
    """Fill the daily count every day: reviews first, then new cards.
    Day 1 has no reviews, so it is all new. While unseen cards remain, at least a fifth of the count
    (or the interview pace, if higher) is kept for new cards so reviews never crowd them out."""
    held = set(p.get('held', []))
    cap = p['daily']
    reviews = due(p, day)
    left = [cid for cid in p['new_order'] if cid not in p['cards'] and cid not in held]
    need = interview_need(p, day, left)
    keep_new = min(len(left), cap, max(max(1, cap // 5) if left else 0, need))
    picked = reviews[:cap - keep_new]
    fresh = left[:min(len(left), cap - len(picked))]
    warn = None
    if need > cap:
        warn = (f'To see every question at least two weeks before your interview, {need} new questions a day are needed. '
                f'A bigger daily count would help.')
    qs = {q['id']: q for q in deck(p['version'], p['senior'])}
    return {'date': day.isoformat(), 'reviews': picked, 'new': fresh,
            'questions': [qs[i] for i in picked + fresh], 'reviews_waiting': max(0, len(reviews) - len(picked)),
            'unseen_left': len(left), 'held': sorted(held), 'pace_note': warn}


def record(p, day, cid, result):
    c = p['cards'].get(cid, {'box': 0, 'seen': 0, 'right': 0})
    c['seen'] += 1
    if result == 'right':
        c['right'] += 1
        c['box'] = min(5, max(c['box'], 1) + 1)  # a new card answered right starts in box 2
    else:
        c['box'] = 1
    c['due'] = (day + dt.timedelta(days=BOXES[c['box']])).isoformat()
    c['last'] = day.isoformat()
    p['cards'][cid] = c
    p['log'].append([day.isoformat(), cid, result[0]])
    return c


def log_session(p, day, minutes, kind):
    """Minutes come from the chat: first question sent to last answer, rounded up, capped at 90. Never estimated."""
    p.setdefault('sessions', []).append({'date': day.isoformat(), 'minutes': max(1, min(90, int(minutes))), 'kind': kind})
    return p['sessions'][-1]


def standards_practiced(p):
    std = {s['code']: s for s in json.loads((ROOT / 'data' / 'standards.json').read_text())['standards']}
    rows = {}
    ever = set(p.get('ever_seen', []))
    for q in deck(p['version'], p['senior']):
        for code in q.get('standards', []):
            r = rows.setdefault(code, {'code': code, 'text': std[code]['text'], 'band': std[code]['band'],
                                       'activity': std[code]['activity'], 'questions': 0, 'practiced': 0, 'solid': 0})
            r['questions'] += 1
            c = p['cards'].get(q['id'])
            if (c and c.get('seen', 0) > 0) or q['id'] in ever:  # attempted at least once, right or wrong; once per question, also after a restart
                r['practiced'] += 1
            if c and c['box'] >= 4:
                r['solid'] += 1
    return list(rows.values())


def study_days(p, include_restored=False, through=None):
    """Deduped dates that count as studied: the answer log, logged sessions, or saved mocks.
    A mock-only day (or a session with no record() calls) still counts. Restored snapshot
    sentinels in the log are included only when include_restored is true (study_streak uses
    that so a snapshot still has a last study day). through (a date or ISO string) keeps
    only dates on or before that day, so a later mock does not change an earlier streak."""
    days = set()
    for e in p.get('log', []):
        if include_restored or e[1] != 'restored':
            days.add(e[0])
    for x in p.get('sessions', []):
        if x.get('date'):
            days.add(x['date'])
    for m in p.get('mocks', []):
        if m.get('date'):
            days.add(m['date'])
    if through is not None:
        cap = through if isinstance(through, str) else through.isoformat()
        days = {x for x in days if x <= cap}
    return days


def study_days_total(p):
    """All-time study day count. After a snapshot restore, restored_days already includes
    earlier mock and session days, so those dates are not counted again."""
    days = {x['date'] for x in p.get('sessions', [])} | {e[0] for e in p.get('log', []) if e[1] != 'restored'}
    if not p.get('restored_days'):
        days |= {m['date'] for m in p.get('mocks', []) if m.get('date')}
    return len(days) + p.get('restored_days', 0)


def study_streak(p, day):
    """Scheduled study days in a row that had a drill or mock, walking back from day.
    Days in paused_days do not break the streak (a trip or a busy week). A gap that is
    not paused does. Older progress files have no paused_days list: treat it as empty."""
    paused = set(p.get('paused_days', []))
    days = study_days(p, include_restored=True, through=day)
    streak, cur = 0, day
    if days and max(days) < day.isoformat() and day.isoformat() not in paused:
        cur = day - dt.timedelta(days=1)
    while True:
        iso = cur.isoformat()
        if iso in days:
            streak += 1
            cur -= dt.timedelta(days=1)
        elif iso in paused:
            cur -= dt.timedelta(days=1)
        else:
            break
    return streak


def set_interview(profile, date=None, progress=None):
    """Set or clear the interview date on the profile (and on progress when given).
    date is a datetime.date, or None to clear."""
    iso = date.isoformat() if date is not None else None
    profile['interview'] = iso
    if progress is not None:
        progress['interview'] = iso
    return {'ok': True, 'interview': iso}


def pause(p, day):
    days = p.setdefault('paused_days', [])
    if day.isoformat() not in days:
        days.append(day.isoformat())
    return {'paused_days': days}


def resume(p, day):
    """Clear paused days on or after today, so the plan starts again."""
    days = [d for d in p.get('paused_days', []) if d < day.isoformat()]
    p['paused_days'] = days
    return {'paused_days': days}


def stats(p, day):
    qs = deck(p['version'], p['senior'])
    boxes = {b: 0 for b in range(0, 6)}
    cats = {}
    for q in qs:
        c = p['cards'].get(q['id'])
        b = c['box'] if c else 0
        boxes[b] += 1
        key = q['section']
        cats.setdefault(key, {'total': 0, 'box4plus': 0})
        cats[key]['total'] += 1
        cats[key]['box4plus'] += b >= 4
    studied = study_days(p, through=day)
    streak = study_streak(p, day)
    r = RULES[(p['version'], p['senior'])]
    last_mocks = p['mocks'][-4:]
    return {
        'total': len(qs), 'unseen': boxes[0], 'boxes': {str(b): boxes[b] for b in range(1, 6)},
        'solid': boxes[4] + boxes[5],  # box 4 or 5 = answered right at least 4 times in a row
        'categories': cats, 'study_days': len(studied), 'streak': streak,
        'due_tomorrow': len(due(p, day + dt.timedelta(days=1))),
        'days_to_interview': (d(p['interview']) - day).days if p.get('interview') else None,
        'mock_rule': r, 'recent_mocks': last_mocks,
        'mastered': boxes[5],  # Library Card "collected": questions in box 5
        'days_log': sorted(studied),
        'study_days_total': study_days_total(p),
        'minutes_total': sum(x['minutes'] for x in p.get('sessions', [])) + p.get('restored_minutes', 0),
        'minutes_last_7': sum(x['minutes'] for x in p.get('sessions', []) if (day - d(x['date'])).days < 7),
        'standards': standards_practiced(p),
        'days_delivered': delivered_days(p),
        'restarts': len(p.get('restarts', [])),
        'mock_passes_in_a_row': next((i for i, m in enumerate(reversed(p['mocks'])) if not m['passed']), len(p['mocks'])),
    }


def snapshot(p):
    """Compact line for memory: one digit (Leitner box 0-5) per question in deck order, plus the last study date."""
    ids = [q['id'] for q in deck(p['version'], p['senior'])]
    boxes = ''.join(str(p['cards'].get(i, {}).get('box', 0)) for i in ids)
    last = max((c['last'] for c in p['cards'].values()), default=None)
    m = ','.join(f"{x['date']}:{x['right']}/{x['asked']}" for x in p['mocks'][-4:])
    days = study_days_total(p)
    mins = sum(x['minutes'] for x in p.get('sessions', [])) + p.get('restored_minutes', 0)
    ever = set(p.get('ever_seen', []))
    extra = f" delivered={delivered_days(p)}"
    if p.get('paused_days'):
        extra += ' paused=' + ','.join(p['paused_days'])
    if ever:
        extra += ' ever=' + ''.join('1' if i in ever else '0' for i in ids) + f" restarts={len(p.get('restarts', []))}"
    return (f"v={p['version']} senior={int(p['senior'])} daily={p['daily']} start={p['start']} interview={p.get('interview') or '-'} "
            f"last={last or '-'} days={days} minutes={mins} held={','.join(p.get('held', [])) or '-'} boxes={boxes} mocks={m or '-'}" + extra)


def restore(line, salt=None):
    kv = dict(part.split('=', 1) for part in line.split())
    senior = kv['senior'] == '1'
    p = init(kv['v'], senior, int(kv['daily']), kv['start'], None if kv['interview'] == '-' else kv['interview'], salt)
    p['held'] = [] if kv.get('held', '-') == '-' else kv['held'].split(',')
    ids = [q['id'] for q in deck(kv['v'], senior)]
    last = None if kv['last'] == '-' else d(kv['last'])
    for i, b in zip(ids, kv['boxes']):
        b = int(b)
        if b and last:
            p['cards'][i] = {'box': b, 'seen': b, 'right': b - 1, 'last': last.isoformat(),
                             'due': (last + dt.timedelta(days=BOXES[b])).isoformat()}
    if kv.get('mocks', '-') != '-':
        for m in kv['mocks'].split(','):
            date, score = m.split(':'); right, asked = score.split('/')
            r = RULES[(kv['v'], senior)]
            p['mocks'].append({'date': date, 'right': int(right), 'asked': int(asked), 'wrong': int(asked) - int(right),
                               'passed': int(right) >= r['pass_at']})
    if last:
        p['log'].append([last.isoformat(), 'restored', 'r'])
    p['restored_days'] = int(kv.get('days', 0))
    p['restored_minutes'] = int(kv.get('minutes', 0))
    # Older lines (before Dec 2026) have no delivered=: every study day was a delivered day.
    p['delivered'] = []
    p['restored_delivered'] = int(kv.get('delivered', kv.get('days', 0)))
    if kv.get('ever'):
        p['ever_seen'] = [i for i, f in zip(ids, kv['ever']) if f == '1']
        p['restarts'] = ['restored'] * int(kv.get('restarts', 1))
    if kv.get('paused') and kv['paused'] != '-':
        p['paused_days'] = kv['paused'].split(',')
    return p


def delivered_days(p):
    """Days a drill or mock was sent. Older progress files (before Dec 2026) have no 'delivered' list:
    every day with a logged session or answer was a delivered day, plus any count carried by restore."""
    if 'delivered' in p:
        return len(set(p['delivered'])) + p.get('restored_delivered', 0)
    dates = {x['date'] for x in p.get('sessions', [])} | {e[0] for e in p.get('log', []) if e[1] != 'restored'}
    if not p.get('restored_delivered') and not p.get('restored_days'):
        dates |= {m['date'] for m in p.get('mocks', []) if m.get('date')}
    return len(dates) + p.get('restored_delivered', p.get('restored_days', 0))


def migrate_delivered(p):
    """Older progress files (before Dec 2026) have no 'delivered' list: start it from the study days already logged."""
    if 'delivered' not in p:
        dates = {x['date'] for x in p.get('sessions', [])} | {e[0] for e in p.get('log', []) if e[1] != 'restored'}
        if not p.get('restored_delivered') and not p.get('restored_days'):
            dates |= {m['date'] for m in p.get('mocks', []) if m.get('date')}
        p['delivered'] = sorted(dates)
        if 'restored_delivered' not in p and p.get('restored_days'):
            p['restored_delivered'] = p['restored_days']
    return p


def mark_delivered(p, day):
    """Count today once as a delivered day. Migrates an older file first, so no earlier day is lost."""
    migrate_delivered(p)
    if day.isoformat() not in p['delivered']:
        p['delivered'].append(day.isoformat())
    return delivered_days(p)


def restart(p, day, salt=None):
    """Start over on the same test: every question goes back to Not seen yet, and the new-question order starts again
    at position 0. Kept: settings, held questions, the answer log (so the streak and study days hold), sessions and
    minutes, practice tests, delivered days. Questions attempted before are remembered in 'ever_seen' so standards
    practiced counts each question once, not again after the restart."""
    ever = set(p.get('ever_seen', [])) | {cid for cid, c in p['cards'].items() if c.get('seen', 0) > 0}
    migrate_delivered(p)
    fresh = init(p['version'], p['senior'], p['daily'], p['start'], p.get('interview'), salt)
    p['cards'] = {}
    p['new_order'] = fresh['new_order']
    p['ever_seen'] = sorted(ever)
    p.setdefault('restarts', []).append(day.isoformat())
    promoted = promote_local(p, salt)  # None when no state is set (local questions are held)
    return {'ok': True, 'questions': len(p['new_order']), 'first_new': p['new_order'][0], 'promoted': promoted,
            'kept': ['streak', 'study days', 'minutes', 'practice tests', 'days delivered', 'local answers', 'settings']}


def report(p, day, name=None):
    """Printable progress report (Markdown) from the Library Card numbers."""
    st = stats(p, day)
    r = st['mock_rule']
    lines = [f"# Civics study report{(' for ' + name) if name else ''}", '',
             f"Test: {p['version']} civics test{' (65/20 list)' if p['senior'] else ''}. Report date: {day.isoformat()}.", '',
             '## Attendance', f"- Study days: {st['study_days_total']}", f"- Days a practice set was sent: {st['days_delivered']}",
             f"- Minutes logged: {st['minutes_total']}", '',
             '## Progress', f"- Questions in plan: {st['total']}", f"- Not seen yet: {st['unseen']}",
             f"- Solid (box 4 or 5): {st['solid']}", f"- Mastered (box 5): {st['mastered']}", '',
             '## Practice tests', f"Rule: up to {r['asked']} asked, pass at {r['pass_at']} right.", '']
    if p['mocks']:
        lines += ['| Date | Right | Wrong | Asked | Passed |', '|---|---|---|---|---|']
        lines += [f"| {m['date']} | {m['right']} | {m['wrong']} | {m['asked']} | {'yes' if m['passed'] else 'no'} |" for m in p['mocks']]
    else:
        lines.append('None yet.')
    lines += ['', '## Standards practiced (C3 Framework, supports practice toward)']
    lines += [f"- {x['code']}: {x['text']} ({x['practiced']} of {x['questions']} practiced (attempted at least once), {x['solid']} solid (box 4 or 5))" for x in st['standards']]
    lines += ['', 'Study aid only. Not legal advice. Not affiliated with or endorsed by USCIS or any government agency.',
              'Questions: official USCIS civics test list (uscis.gov/citizenship). Standards: C3 Framework, NCSS (socialstudies.org/standards/c3).']
    return '\n'.join(lines) + '\n'


# ------------------------------------------------------------------ mock test
def mock(version, senior, seed, held=()):
    """Held questions (state questions without a state, the representative question without a district)
    are left out and the draw comes from the rest of the list."""
    r = RULES[(version, senior)]
    pool = [q for q in deck(version, senior) if q['id'] not in set(held)]
    rng = rng_for('mock', seed, version, senior)
    picked = rng.sample(pool, r['asked'])
    return {'version': version, 'senior': senior, 'rule': r, 'questions': picked, 'left_out': sorted(held),
            'note': 'Questions are picked at random. The real test is drawn by a USCIS system and asked aloud by an officer.'}


def mock_score(version, senior, results):
    r = RULES[(version, senior)]
    right = wrong = asked = 0
    stopped = None
    for ch in results.upper():
        if ch not in 'RW':
            continue
        asked += 1
        right += ch == 'R'
        wrong += ch == 'W'
        if right >= r['pass_at']:
            stopped = 'pass'; break
        if wrong >= r['fail_at']:
            stopped = 'fail'; break
    return {'asked': asked, 'right': right, 'wrong': wrong, 'passed': right >= r['pass_at'],
            'finished': stopped is not None or asked >= r['asked'], 'stopped_because': stopped, 'rule': r}


# ------------------------------------------------------------------ live lookups (never cached in the repo)
def fetch(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode('utf-8', 'replace')


def text_of(page):
    page = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', page, flags=re.S)
    page = re.sub(r'<[^>]+>', '\n', page)
    lines = [re.sub(r'\s+', ' ', html.unescape(l)).strip() for l in page.split('\n')]
    return [l for l in lines if l]


def current_federal(version):
    """Read the answers on USCIS's Check for Test Updates page for one test version."""
    lines = text_of(fetch(TEST_UPDATES))
    ri = next((i for i, l in enumerate(lines) if l.startswith('Last Reviewed/Updated')), None)
    reviewed = None
    if ri is not None:
        m = re.search(r'\d{2}/\d{2}/\d{4}', ' '.join(lines[ri:ri + 2]))
        reviewed = m.group(0) if m else None
    head = 'Civics Test (2008 Version) Updates' if version == '2008' else 'Civics Test (2025 Naturalization Civics Test) Updates'
    try:
        i = lines.index(head)
    except ValueError:
        raise SystemExit('USCIS page layout changed: section heading not found. Send the owner to ' + TEST_UPDATES)
    items, cur = {}, None
    for l in lines[i + 1:]:
        if l.startswith('Civics Test (') or l.startswith('Last Reviewed'):
            break
        m = re.match(r'^(\d+)\.\s*(.+)$', l)
        if m:
            cur = int(m.group(1)); items[cur] = {'question': m.group(2).replace(' ?', '?').rstrip('* ').strip(), 'answers': []}
        elif cur:
            if re.fullmatch(r'[*?\s]+', l):
                if '?' in l and not items[cur]['question'].endswith('?'):
                    items[cur]['question'] += '?'
                continue
            items[cur]['answers'].append(l)
    for n, it in items.items():
        # join "Visit senate.gov to find ..." fragments that the link markup split up
        joined = ' '.join(it['answers'])
        it['answers'] = [a for a in it['answers'] if not a.startswith(('Visit', 'to find', 'senate.gov', 'house.gov', 'usa.gov'))]
        it['answers'] = [a for a in it['answers'] if a not in ('to find your state’s U.S. Senators.', 'to find your U.S. Representative.', 'to find the Governor of your state.')]
        it['answers'] = [re.sub(r'\s*Visit$', '', a) for a in it['answers']]
        it['raw'] = joined
    return {'version': version, 'source': TEST_UPDATES, 'page_last_reviewed': reviewed,
            'fetched': dt.datetime.now().astimezone().isoformat(timespec='minutes'), 'items': items}


def current_senators(state):
    st = state.upper()
    if st == 'DC' or st in TERRITORIES:
        return {'state': st, 'senators': [], 'answer': 'D.C. or the territory where you live has no U.S. senators (official answer note).',
                'source': 'https://www.uscis.gov/citizenship/testupdates'}
    root = ET.fromstring(fetch('https://www.senate.gov/general/contact_information/senators_cfm.xml'))
    sen = [f"{m.findtext('first_name').strip()} {m.findtext('last_name').strip()}"
           for m in root.iter('member') if (m.findtext('state') or '').strip() == st]
    if not sen:
        raise SystemExit(f'No senators found for {st}. Send the owner to https://www.senate.gov/senators/senators-contact.htm')
    return {'state': st, 'senators': sen, 'source': 'https://www.senate.gov/senators/senators-contact.htm',
            'fetched': dt.datetime.now().astimezone().isoformat(timespec='minutes')}


def current_governor(state):
    st = state.upper() if len(state) == 2 else next((k for k, v in STATES.items() if v == state.lower().replace(' ', '-')), None)
    if not st:
        raise SystemExit('unknown state ' + state)
    if st == 'DC':
        return {'state': 'DC', 'governor': None, 'answer': 'D.C. does not have a governor (official answer note).'}
    url = f'https://www.usa.gov/states/{STATES[st]}'
    lines = text_of(fetch(url))
    gov = None
    for i, l in enumerate(lines):
        m = re.match(r'^(?:Contact )?Governor\s+(.+)$', l)
        if m and not re.match(r'^(?:Contact )?Governor (?:of|\'s)', l):
            gov = m.group(1).strip(); break
    if not gov:
        raise SystemExit(f'Governor not found on {url}. Send the owner to https://www.usa.gov/states-and-territories')
    return {'state': st, 'governor': gov, 'source': url, 'fetched': dt.datetime.now().astimezone().isoformat(timespec='minutes')}


def current_capital(state):
    st = state.upper()
    if st == 'DC':
        return {'state': 'DC', 'capital': None, 'answer': 'D.C. is not a state and does not have a capital (official answer note).'}
    caps = json.loads((ROOT / 'data' / 'capitals.json').read_text())
    return {'state': st, 'capital': caps['capitals'][st], 'also_accepted': caps.get('also_accepted', {}).get(st, []),
            'note': caps['note'], 'sources': caps['sources']}


def current_representative(state, district=None):
    st = state.upper()
    root = ET.fromstring(fetch('https://clerk.house.gov/xml/lists/MemberData.xml'))
    published = root.get('publish-date')
    rows = []
    for m in root.iter('member'):
        sd = m.findtext('statedistrict') or ''
        if not sd.startswith(st):
            continue
        info = m.find('member-info')
        name = (info.findtext('official-name') or '').strip()
        rows.append({'district': sd[2:].lstrip('0') or 'At large', 'name': name or 'Vacant'})
    if district:
        want = str(district).lstrip('0') or 'At large'
        rows = [r for r in rows if r['district'] == want or (want.lower() in ('at large', 'al') and r['district'] == 'At large')]
    return {'state': st, 'members': rows, 'list_published': published,
            'source': 'https://clerk.house.gov/Members', 'find_by_zip': 'https://www.house.gov/representatives/find-your-representative',
            'fetched': dt.datetime.now().astimezone().isoformat(timespec='minutes')}


# ------------------------------------------------------------------ validation
def validate():
    data = load()
    errs = []
    for v, exp in (('2025', 128), ('2008', 100)):
        qs = deck(v)
        if len(qs) != exp:
            errs.append(f'{v}: {len(qs)} questions, expected {exp}')
        if [q['number'] for q in qs] != list(range(1, exp + 1)):
            errs.append(f'{v}: numbering is not 1..{exp}')
        if len(deck(v, True)) != 20:
            errs.append(f'{v}: 65/20 set has {len(deck(v, True))}, expected 20')
        for q in qs:
            if not q['answers']:
                errs.append(q['id'] + ' has no answers')
            if q['flags']['changes_over_time'] and not q['current_answer_key']:
                errs.append(q['id'] + ' changes over time but has no lookup key')
    std = {x['code'] for x in json.loads((ROOT / 'data' / 'standards.json').read_text())['standards']}
    for q in data['questions']:
        for code in q.get('standards', []):
            if code not in std:
                errs.append(f"{q['id']} tag {code} not in standards.json")
    for k in RULES.values():
        if not (k['pass_at'] + k['fail_at'] == k['asked'] + 1):
            errs.append(f'rule {k} stop points do not add up')
    return {'ok': not errs, 'errors': errs, 'counts': {v: i['count'] for v, i in data['versions'].items()}}


# ------------------------------------------------------------------ cli
def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    a = sp.add_parser('version'); a.add_argument('--filed'); a.add_argument('--not-filed', action='store_true')
    a = sp.add_parser('deck'); a.add_argument('--version', required=True); a.add_argument('--senior', action='store_true')
    a = sp.add_parser('init'); a.add_argument('--version', required=True); a.add_argument('--senior', action='store_true')
    a.add_argument('--daily', type=int, required=True); a.add_argument('--start', required=True)
    a.add_argument('--interview'); a.add_argument('--salt'); a.add_argument('--out', required=True)
    a.add_argument('--state'); a.add_argument('--district', help="district number, 'at-large', or 'name' when the owner gave a checked name")
    a = sp.add_parser('set-local'); a.add_argument('--progress', required=True); a.add_argument('--state'); a.add_argument('--district'); a.add_argument('--salt')
    for name in ('today', 'stats'):
        a = sp.add_parser(name); a.add_argument('--progress', required=True); a.add_argument('--date', required=True)
    a = sp.add_parser('record'); a.add_argument('--progress', required=True); a.add_argument('--date', required=True)
    a.add_argument('--id', required=True); a.add_argument('--result', choices=['right', 'wrong'], required=True)
    a = sp.add_parser('mock'); a.add_argument('--version', required=True); a.add_argument('--senior', action='store_true'); a.add_argument('--seed', required=True)
    a.add_argument('--progress', help='leave out questions held in this progress file')
    a.add_argument('--state'); a.add_argument('--district')
    a = sp.add_parser('mock-score'); a.add_argument('--version', required=True); a.add_argument('--senior', action='store_true'); a.add_argument('--results', required=True)
    a.add_argument('--progress'); a.add_argument('--date')
    a = sp.add_parser('current'); a.add_argument('what', choices=['federal', 'senators', 'governor', 'representative', 'capital'])
    a.add_argument('--version', default='2025'); a.add_argument('--state'); a.add_argument('--district')
    a = sp.add_parser('log-session'); a.add_argument('--progress', required=True); a.add_argument('--date', required=True)
    a.add_argument('--minutes', type=int, required=True); a.add_argument('--kind', choices=['drill', 'mock', 'extra'], default='drill')
    a = sp.add_parser('report'); a.add_argument('--progress', required=True); a.add_argument('--date', required=True); a.add_argument('--name')
    a = sp.add_parser('snapshot'); a.add_argument('--progress', required=True)
    a = sp.add_parser('restore'); a.add_argument('--line', required=True); a.add_argument('--salt'); a.add_argument('--out', required=True)
    a = sp.add_parser('mark-delivered'); a.add_argument('--progress', required=True); a.add_argument('--date', required=True)
    a = sp.add_parser('restart'); a.add_argument('--progress', required=True); a.add_argument('--date', required=True); a.add_argument('--salt')
    a = sp.add_parser('pause'); a.add_argument('--progress', required=True); a.add_argument('--date', required=True)
    a = sp.add_parser('resume'); a.add_argument('--progress', required=True); a.add_argument('--date', required=True)
    a = sp.add_parser('set-interview'); a.add_argument('--profile', required=True)
    a.add_argument('--date', help='YYYY-MM-DD'); a.add_argument('--clear', action='store_true')
    a.add_argument('--progress', help='progress.json to update too; default: progress.json next to the profile')
    sp.add_parser('validate')
    x = ap.parse_args()

    if x.cmd == 'version':
        out(which_version(None if x.not_filed or not x.filed else x.filed))
    elif x.cmd == 'deck':
        out([{'id': q['id'], 'question': q['question']} for q in deck(x.version, x.senior)])
    elif x.cmd == 'init':
        p = init(x.version, x.senior, x.daily, x.start, x.interview, x.salt, x.state, x.district)
        Path(x.out).parent.mkdir(parents=True, exist_ok=True)
        Path(x.out).write_text(json.dumps(p, indent=1))
        out({'ok': True, 'questions': len(p['new_order']), 'held': p['held'], 'first_new': p['new_order'][0]})
    elif x.cmd == 'set-local':
        p = json.loads(Path(x.progress).read_text())
        r = set_local(p, x.state, x.district, x.salt)
        Path(x.progress).write_text(json.dumps(p, indent=1))
        out(r)
    elif x.cmd == 'today':
        out(today(json.loads(Path(x.progress).read_text()), d(x.date)))
    elif x.cmd == 'stats':
        out(stats(json.loads(Path(x.progress).read_text()), d(x.date)))
    elif x.cmd == 'record':
        p = json.loads(Path(x.progress).read_text())
        c = record(p, d(x.date), x.id, x.result)
        Path(x.progress).write_text(json.dumps(p, indent=1))
        out({'id': x.id, **c})
    elif x.cmd == 'mock':
        if x.progress:
            held = json.loads(Path(x.progress).read_text()).get('held', [])
        else:
            held = state_holds(x.version, x.senior, x.state, x.district)
        out(mock(x.version, x.senior, x.seed, held))
    elif x.cmd == 'mock-score':
        s = mock_score(x.version, x.senior, x.results)
        if x.progress and s['finished']:
            p = json.loads(Path(x.progress).read_text())
            p['mocks'].append({'date': x.date, 'right': s['right'], 'wrong': s['wrong'], 'asked': s['asked'], 'passed': s['passed']})
            Path(x.progress).write_text(json.dumps(p, indent=1))
        out(s)
    elif x.cmd == 'current':
        if x.what == 'federal':
            out(current_federal(x.version))
        elif x.what == 'senators':
            out(current_senators(x.state))
        elif x.what == 'governor':
            out(current_governor(x.state))
        elif x.what == 'capital':
            out(current_capital(x.state))
        else:
            out(current_representative(x.state, x.district))
    elif x.cmd == 'log-session':
        p = json.loads(Path(x.progress).read_text())
        out(log_session(p, d(x.date), x.minutes, x.kind))
        Path(x.progress).write_text(json.dumps(p, indent=1))
    elif x.cmd == 'report':
        print(report(json.loads(Path(x.progress).read_text()), d(x.date), x.name), end='')
    elif x.cmd == 'snapshot':
        print(snapshot(json.loads(Path(x.progress).read_text())))
    elif x.cmd == 'restore':
        p = restore(x.line, x.salt)
        Path(x.out).parent.mkdir(parents=True, exist_ok=True)
        Path(x.out).write_text(json.dumps(p, indent=1))
        out({'ok': True, 'cards_restored': len(p['cards'])})
    elif x.cmd == 'mark-delivered':
        p = json.loads(Path(x.progress).read_text())
        n = mark_delivered(p, d(x.date))
        Path(x.progress).write_text(json.dumps(p, indent=1))
        out({'ok': True, 'days_delivered': n})
    elif x.cmd == 'restart':
        p = json.loads(Path(x.progress).read_text())
        r = restart(p, d(x.date), x.salt)
        Path(x.progress).write_text(json.dumps(p, indent=1))
        out(r)
    elif x.cmd == 'pause':
        p = json.loads(Path(x.progress).read_text())
        r = pause(p, d(x.date))
        Path(x.progress).write_text(json.dumps(p, indent=1))
        out(r)
    elif x.cmd == 'resume':
        p = json.loads(Path(x.progress).read_text())
        r = resume(p, d(x.date))
        Path(x.progress).write_text(json.dumps(p, indent=1))
        out(r)
    elif x.cmd == 'set-interview':
        if bool(x.clear) == bool(x.date):
            ap.error('set-interview requires exactly one of --date YYYY-MM-DD or --clear')
        profile_path = Path(x.profile)
        profile = json.loads(profile_path.read_text())
        progress_path = Path(x.progress) if x.progress else profile_path.parent / 'progress.json'
        progress = json.loads(progress_path.read_text()) if progress_path.exists() else None
        r = set_interview(profile, None if x.clear else d(x.date), progress)
        profile_path.write_text(json.dumps(profile, indent=1))
        if progress is not None:
            progress_path.write_text(json.dumps(progress, indent=1))
        out(r)
    elif x.cmd == 'validate':
        r = validate(); out(r); sys.exit(0 if r['ok'] else 1)


if __name__ == '__main__':
    main()
