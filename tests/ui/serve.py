# Screen checks (tests/ui/run.sh): the full dashboard (gateway/html/app.html + gateway/ui) with fake API data shaped like prod on 22 Nov, and the screens added since.
import http.server, sys, os, json, mimetypes, datetime, re, urllib.parse
REPO, HERE = sys.argv[1], os.path.dirname(os.path.abspath(__file__))
UI, ASSETS = os.path.join(REPO, 'gateway/ui'), os.path.join(REPO, 'assets')
today = datetime.date.today(); tom = today + datetime.timedelta(days=1)
d, t = today.isoformat(), tom.isoformat()
# Today and tomorrow follow the clock, not the moment the server started: a run that crosses midnight (late-evening
# runs, CI's UTC runners) would otherwise show yesterday's "today" to checks that work out today for themselves.
# Home's Next: something still to come today, 40 minutes from each request (not from when the server started: a run
# longer than that, or one late in the evening, saw it gone or on tomorrow, and Next's minimum measured "Nothing more
# today" instead). Late in the evening it stays today, at 23:59 at the latest.
def _soon():
    now = datetime.datetime.now()
    return min(now + datetime.timedelta(minutes=40), now.replace(hour=23, minute=59, second=0, microsecond=0)).strftime('%Y-%m-%d %H:%M')
def _home_today():
    return {'date': d, 'busy': [], 'calendars': {'bela': 'Béla', 'household': 'Household'}, 'events': [
      {'id': 'bela/call-jo.ics', 'start': f'{d} 15:00', 'end': f'{d} 15:30', 'title': 'Call Jo', 'calendar': 'bela', 'read_only': True},
      {'start': _soon(), 'title': 'Dinner with Jo', 'calendar': 'household'},
      {'start': f'{t} 21:00', 'title': 'Quiz night', 'calendar': 'bela', 'location': 'https://maps.app.goo.gl/abc'},
      {'start': f'{t} 21:00', 'title': 'Quiz night drinks', 'calendar': 'bela'},
      {'start': f'{t}', 'all_day': True, 'title': "Sam's birthday", 'calendar': 'bela'},
      {'start': f'{t}', 'all_day': True, 'title': 'Rubbish bins', 'calendar': 'household'}]}
def _tiny_png(n):
    """A small solid PNG, a different colour for each picture (13 Dec: the shop sheet's fake pictures)."""
    import zlib, struct
    rgb = [(200, 120, 60), (60, 120, 200), (90, 170, 100), (170, 90, 170), (200, 200, 70), (90, 90, 90)][n % 6]
    raw = b''.join(b'\x00' + bytes(rgb) * 32 for _ in range(32))
    def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 32, 32, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')

def _fresh():
    global today, tom, d, t
    if datetime.date.today() == today: return
    today = datetime.date.today(); tom = today + datetime.timedelta(days=1)
    d, t = today.isoformat(), tom.isoformat()
    FAKE['/api/v2/home']['today'] = _home_today()
    for _job in (EXTRA.get('/api/v2/agents/gary/status') or {}).get('jobs', []):
        if _job.get('name') == 'daily-question': _job['next_run'] = datetime.datetime.combine(tom, datetime.time(10)).astimezone().isoformat()
AG = lambda n, dn, mx, own=True: {'name': n, 'display_name': dn, 'matrix_id': mx, 'running': True, 'model_up': True, 'voice': True, 'shared': n == 'household', 'household': n == 'household'}
# Settings › Shopify (gateway/shopify_settings.py): what was saved; 'next' is the state a save leads to; 'test' what Test says.
# Your own chat account (12 Dec, checks/chat_first_setup.mjs): the cookie fake_chat_account=none means there is none yet;
# the POST that makes it is kept here (its password as 'pw'); the password 'wrong' is refused.
CHAT_ACCOUNT = {'made': [], 'asked': 0}
SHOP_OPEN = []        # 13 Dec: what the sheet's Buy and See it sent to /open (last one read at /__shop_open)
SHOPIFY = {'saved': False, 'api_key': '', 'profile': '', 'state': 'none', 'next': 'connected', 'test': 'Connected', 'posts': []}

# Side panels (13 Dec, gateway/panels_api.py): in memory, enough of the real rules for the checks: a Compare made from a
# message (one per room and message), edits with {v, ops} (op/set/del/title as gateway/panel_kinds.py), a stale v that
# touches the same offer answers 409 with the current copy, versions, restore and delete. POST /__panels: {reset: true},
# {agent_edit: {id, ops}} (an edit made by the agent), {delete_right: false} (a member who may not delete), {gone: id}.
PANELS = {'by_id': {}, 'n': 0, 'can_delete': True, 'asked': []}
def _panel_view(pn, full=True):
    out = {'id': pn['id'], 'kind': pn['kind'], 'title': pn['title'], 'v': pn['v'], 'updated_at': pn['updated_at'], 'by': pn['by']}
    if full: out.update(data=pn['data'], can_delete=PANELS['can_delete'])
    return out
def _panel_ops(pn, ops, by, what=None):
    import time
    data = json.loads(json.dumps(pn['data'])); title = pn['title']; touched = set()
    for op in ops:
        k = op.get('op')
        if k == 'set':
            o = next((x for x in data['offers'] if x['id'] == op.get('id')), None)
            if not o: return 400, {'error': 'that offer is not in the comparison'}
            if 'note' in op:
                if op['note']: o['note'] = op['note']
                else: o.pop('note', None)
            if 'pick' in op:
                for x in data['offers']: x.pop('pick', None)
                if op['pick']: o['pick'] = True
                touched.add('pick')
            touched.add(op['id'])
        elif k == 'del':
            data['offers'] = [x for x in data['offers'] if x['id'] != op.get('id')]
            touched.update({op['id'], 'pick'})
        elif k == 'title': title = op.get('title', ''); touched.add('title')
        else: return 400, {'error': 'that edit is not allowed here'}
    if not data['offers']: return 400, {'error': 'a comparison holds 1 to 6 offers'}
    pn['v'] += 1; pn['data'] = data; pn['title'] = title; pn['by'] = by; pn['updated_at'] = time.time()
    pn['versions'].append({'v': pn['v'], 'data': data, 'by': by, 'at': pn['updated_at'], 'what': what or 'Changed a note'})
    pn['touch'][pn['v']] = touched
    return 200, None
def panels_api(method, path, query, body):
    import time as _t
    m = re.fullmatch(r'/api/v2/panels(?:/(pn_[0-9a-f]{24}))?(?:/(versions|restore))?', path)
    if not m: return 404, {'error': 'not_found'}
    pid, sub = m.group(1), m.group(2)
    PANELS['asked'].append([method, path, query, body])
    if not pid:
        if method == 'GET':
            q = dict(x.split('=', 1) for x in query.split('&') if '=' in x)
            from urllib.parse import unquote
            return 200, [_panel_view(p, False) for p in PANELS['by_id'].values() if not p.get('gone') and p['room'] == unquote(q.get('room', '')) and p['thread'] == unquote(q.get('thread', ''))]
        ids = body.get('offers') or []
        if body.get('kind') != 'compare' or not (2 <= len(ids) <= 6) or not all(re.fullmatch(r'of_([a-f2-3])\1{23}', str(i)) for i in ids):
            return 404 if ids and not all(re.fullmatch(r'of_([a-f2-3])\1{23}', str(i)) for i in ids) else 400, {'error': 'not_found'}
        for p in PANELS['by_id'].values():
            if p['room'] == body.get('room') and p['from_event'] == body.get('from_event') and body.get('from_event'): return 200, _panel_view(p)
        PANELS['n'] += 1; pid = 'pn_%024x' % PANELS['n']; now = _t.time()
        data = {'offers': [{'id': i} for i in ids]}
        PANELS['by_id'][pid] = {'id': pid, 'room': body.get('room'), 'thread': body.get('thread') or '', 'kind': 'compare', 'title': body.get('title') or 'Compare', 'v': 1,
            'data': data, 'by': 'gary', 'updated_at': now, 'from_event': body.get('from_event'),
            'versions': [{'v': 1, 'data': data, 'by': 'gary', 'at': now, 'what': 'Compared %d offers' % len(ids)}], 'touch': {}}
        return 200, _panel_view(PANELS['by_id'][pid])
    pn = PANELS['by_id'].get(pid)
    if not pn or pn.get('gone'): return 404, {'error': 'not_found'}
    if method == 'GET' and sub == 'versions':
        return 200, [{'v': x['v'], 'at': x['at'], 'by': x['by'], 'what': x['what']} for x in reversed(pn['versions'])]
    if method == 'GET':
        q = dict(x.split('=', 1) for x in query.split('&') if '=' in x)
        if q.get('v') and int(q['v']) == pn['v']: return 200, {'same': True}
        return 200, _panel_view(pn)
    if method == 'POST' and sub == 'restore':
        old = next((x for x in pn['versions'] if x['v'] == body.get('v')), None)
        if not old: return 404, {'error': 'not_found'}
        pn['v'] += 1; pn['data'] = json.loads(json.dumps(old['data'])); pn['by'] = 'gary'; pn['updated_at'] = _t.time()
        pn['versions'].append({'v': pn['v'], 'data': pn['data'], 'by': pn['by'], 'at': pn['updated_at'], 'what': 'Restored version %d' % old['v']})
        pn['touch'][pn['v']] = {'*'}
        return 200, {'v': pn['v'], 'data': pn['data'], 'title': pn['title']}
    if method == 'PATCH':
        base, ops = body.get('v'), body.get('ops') or []
        if base != pn['v']:
            mine = set()
            for o in ops: mine |= {o.get('id')} | ({'pick'} if 'pick' in o or o.get('op') == 'del' else set()) | ({'title'} if o.get('op') == 'title' else set())
            theirs = set().union(*[pn['touch'].get(v, set()) for v in range(base + 1, pn['v'] + 1)]) if isinstance(base, int) else {'*'}
            clash = (mine & theirs) | (mine if '*' in theirs else set())
            if clash: return 409, {'error': 'conflict', 'conflict': sorted(c for c in clash if c), 'v': pn['v'], 'data': pn['data']}
        code, err = _panel_ops(pn, ops, 'gary')
        return (code, err) if err else (200, {'v': pn['v'], 'data': pn['data'], 'title': pn['title']})
    if method == 'DELETE':
        if not PANELS['can_delete']: return 403, {'error': 'forbidden'}
        pn['gone'] = True; return 200, {'ok': True}
    return 405, {'error': 'method'}
def panels_control(body):
    if body.get('reset'): PANELS.update(by_id={}, n=0, can_delete=True, asked=[])
    if 'delete_right' in body: PANELS['can_delete'] = bool(body['delete_right'])
    mk = body.get('make')       # 13 Dec: a panel the agent made (agent_panels): {id, title, offers, room?}; its chip is posted by the check
    if mk:
        import time as _t
        data = {'offers': [{'id': i} for i in mk['offers']]}; now = _t.time()
        PANELS['by_id'][mk['id']] = {'id': mk['id'], 'room': mk.get('room', '!dm:test'), 'thread': '', 'kind': 'compare', 'title': mk.get('title', 'Compare'), 'v': 1, 'data': data, 'by': 'agent',
            'updated_at': now, 'from_event': None, 'versions': [{'v': 1, 'data': data, 'by': 'agent', 'at': now, 'what': 'Compared %d offers' % len(mk['offers'])}], 'touch': {}}
    ae = body.get('agent_edit')
    if ae: _panel_ops(PANELS['by_id'][ae['id']], ae['ops'], 'agent', ae.get('what') or 'Changed a note')
    return {'asked': PANELS['asked'], 'panels': [{k: v for k, v in p.items() if k not in ('versions', 'touch')} for p in PANELS['by_id'].values()]}

FAKE = {
  '/api/v2/me': {'username': 'gary', 'display_name': 'Gary', 'role': 'admin', 'admins': ['Gary'], 'matrix_id': '@gary:test', 'look': 'default', 'prefs': {'models_shown': ['server-192-0-2-10-8080', 'queue', 'speed', 'who', 'pc', 'pause', 'ground', 'cost', 'totals', 'overtime'], 'widgets': ['weather', 'next', 'messages', 'coming', 'lights', 'lists'], 'tips_seen': ['home', 'home.phone', 'home.2', 'agents', 'agents.more', 'agents.3', 'agents.4', 'chat', 'chat.phone', 'chat.more', 'chat.2', 'group', 'notifications', 'notifications.2', 'routines', 'calendar', 'calendar.phone', 'calendar.desktop', 'lists', 'brain', 'brainPage', 'vault', 'settings', 'settings.phone', 'settings.desktop'], 'lists_open': ['personal/Video games', 'shared/Shopping list', 'shared/To do']}, 'agent_colours': {'gary': '#6d74ff', 'household': '#5fd49a', 'bela': '#a35bd6'}, 'version': {'commit': 'abc1234', 'date': 1795392000}},
  '/api/v2/home': {'me': 'gary', 'agent': {'name': 'gary', 'display_name': "Gary's agent"}, 'model_up': True, 'model_off_since': None, 'brain_changes': [],
    'today': _home_today()},
  '/api/v2/noticeboard': {'waiting': [], 'log': []},
  '/api/v2/agents': {'agents': [{**AG('household', 'Household agent', '@household-agent:test'), 'home_room': '!group:test', 'household_id': 'household', 'household_name': 'Home'}, AG('gary', "Gary's agent", '@gary-agent:test')], 'others': [AG('bela', "Béla's agent", '@bela-agent:test')]},
  '/api/v2/activity': {'working': [], 'model_up': True},
  '/api/v2/agents/identity-resets': {'resets': []},
  '/api/v2/notifications': {'items': [], 'seen_until': 0},
  '/api/v2/agents/household/brain/page': {'text': '## Shopping list\n- [ ] pasta\n- [ ] lemon\n- [ ] something sweet\n## To-do\n- [ ] Return library books\n- [ ] a\n- [ ] b\n- [ ] c\n- [ ] d\n## Holiday\n- [ ] Book the ferry\n- [ ] x\n- [ ] y\n- [ ] z\n- [ ] w\n- [ ] v\n'},
}
# Settings › Notifications (30 Nov): the kinds, as the real server lists them, nothing chosen yet.
sys.path.insert(0, REPO)
from gateway import notify_prefs as _np                # standard library only
sys.path.insert(0, HERE)
import brain_fixture as BRAIN                          # Gary's made-up brain (Brain phase 1, 4 Dec)
FAKE['/api/v2/notifications/settings'] = _np.settings_for({}, True, widgets=[('services', 'Services'), ('backups', 'Backups')])
# Settings › Permissions (3 Dec): the grid as the real derivation draws it (gateway/permissions.py, standard library
# only), from made-up definitions: a person's agent with mail, the household agent, and an agent with no calendar.
from gateway import permissions as _perm
try:
    import aiohttp as _aiohttp      # noqa: F401: the speaker's checks import the agents' module, which imports it
except ImportError:                 # this server runs on the standard library: an empty stand-in, only to import
    import types as _types
    sys.modules['aiohttp'] = _types.ModuleType('aiohttp')
_PERM_AGENTS = {
  'gary': {'display_name': "Gary's agent", 'owners': ['gary'], 'noticeboard': True, 'speaker_name': 'Juno', 'speaker_voice': 'en_GB-alan-medium',
           'calendar': {'enabled': True, 'person': 'gary'}, 'mail': {'enabled': True, 'person': 'gary', 'calendar': True},
           'house': {'enabled': True, 'domains': ['light', 'scene', 'todo', 'switch', 'vacuum']}, 'web': {'enabled': True},
           'advisor': {'enabled': True, 'person': 'gary'}, 'model': {'provider': 'lmstudio', 'default': 'qwen/qwen3.6-35b-a3b', 'gateway': True}},
  'household': {'display_name': 'Household agent', 'role': 'household', 'owners': ['gary', 'bela'], 'noticeboard': True, 'speaker_name': 'Home',
                'calendar': {'enabled': True, 'free_busy': {'gary': 'Gary', 'bela': 'Béla'}}, 'house': {'enabled': True, 'domains': ['light', 'scene', 'todo', 'switch', 'vacuum']},
                'homelab_alerts': {'enabled': True}, 'homelab': {'enabled': True, 'changes': True}, 'model': {'provider': 'lmstudio', 'default': 'qwen/qwen3.6-35b-a3b', 'gateway': True}},
  'bela': {'display_name': "Béla's agent", 'owners': ['bela'], 'noticeboard': True, 'web': {'enabled': True},
           'house': {'enabled': True, 'domains': ['light', 'scene']}, 'model': {'provider': 'lmstudio', 'default': 'qwen/qwen3.6-35b-a3b', 'gateway': True}},
}
_NOWHERE = os.path.join(HERE, 'no-such-home')
# Stage 2 (4 Dec): editable by the admin; the household's table kept in a folder of this run (gateway/permission_table.py),
# a second household ("rivers", one agent of its own) answered for ?household=rivers. The list of households has the
# first only: checks/permissions_edit.mjs adds the second itself, to see the picker.
import tempfile as _tempfile
from gateway import permission_table as _pt
_PERM_AGENTS['sam'] = {'display_name': "Sam's agent", 'owners': ['sam'], 'calendar': {'enabled': True, 'person': 'sam'},
                       'model': {'provider': 'lmstudio', 'default': 'qwen/qwen3.6-35b-a3b'}}
# The robot vacuum (4 Dec): this made-up machine has one set up (its own file, as docs/house.md), so its cell is real.
_PERM_CONFIG = _tempfile.mkdtemp(prefix='logos-perm-config-')
os.makedirs(os.path.join(_PERM_CONFIG, 'logos'))
with open(os.open(os.path.join(_PERM_CONFIG, 'logos', 'house-vacuum.json'), os.O_WRONLY | os.O_CREAT, 0o600), 'w') as _f:
    json.dump({'entity': 'vacuum.example_robot', 'room_names': {'3': 'Study'}, 'hide_rooms': [4],
               'presets': {'After dinner': {'rooms': ['Kitchen', 'Hall'], 'mode': 'hoover'}}}, _f)
# Jellyseerr "set up" on this made-up machine (7 Dec; docs/home-connectors.md), so "Jellyseerr and Docmost" is a real cell.
with open(os.open(os.path.join(_PERM_CONFIG, 'logos', 'jellyseerr'), os.O_WRONLY | os.O_CREAT, 0o600), 'w') as _f:
    _f.write('JELLYSEERR_URL=http://192.0.2.30:5055\nJELLYSEERR_API_KEY=made-up-key\n')
_PERM_ENV = {'HOME': _NOWHERE, 'XDG_CONFIG_HOME': _PERM_CONFIG, 'LOGOS_HOME': _tempfile.mkdtemp(prefix='logos-perm-')}
_PERM_SHOWN = {'household': ['gary', 'household', 'bela'], 'rivers': ['sam'], 'empty': []}
_PERM_HH_NAMES = {'household': 'Household', 'rivers': 'The Rivers', 'empty': 'The Empties'}
from gateway import households as _hh_mod
def perm_households(ids):
    """POST /__perm_households {households: [ids]}: the households on this made-up install (none given: the one, as
    before). 'empty' has no agent, as a household set up before its agents are."""
    _f = _hh_mod.path(_PERM_ENV)
    if not ids:
        if _f.exists(): _f.unlink()
        return
    _hh_mod.write(_PERM_ENV, {'households': [{'id': i, 'name': _PERM_HH_NAMES[i], 'addons': {}} for i in ids], 'people': {}})
def perm_grid(hid='household'):
    # The household picker's list is the real one (gateway/permissions.py households_for): the households with an agent.
    _hs = _perm.households_for(_PERM_ENV, _PERM_AGENTS, 'gary', True, {i for i, names in _PERM_SHOWN.items() if names})
    _offered = [h['id'] for h in _hs['list']]
    # (with no households file here, any household of _PERM_SHOWN is answered for when asked, as before the picker offered fewer)
    hid = hid if hid in _offered or (hid in _PERM_SHOWN and not _hh_mod.path(_PERM_ENV).exists()) else (_hs['default'] or 'household')
    # The switches and plugs ticked on Settings › Switches and plugs (switches_put) are the house service's list, which
    # the "Switches and plugs" cell reads: "Nothing chosen" until one is ticked.
    from gateway import house_host as _hhost
    _tick_dir = _hhost.config_dir(_PERM_ENV); _tick_dir.mkdir(parents=True, exist_ok=True)
    (_tick_dir / _hhost.SWITCHES_FILE).write_text(json.dumps({'switches': sorted(globals().get('_SWITCHES_TICKED') or [])}))
    data = _pt.load(_PERM_ENV, hid)
    waiting = {n: w for n in _PERM_SHOWN[hid] for w in [_pt.waiting(data, n, _perm.role_of(_PERM_AGENTS[n]))] if w}
    out = _perm.derive(_PERM_AGENTS, _PERM_SHOWN[hid], _PERM_ENV, {'gary': {'logos_net_example_org_443': {}}},
                       levels=_pt.in_force(data), waiting=waiting)
    for _a in out['agents']: _a['yours'] = _a['name'] in ('gary', 'household')
    out.update(admin=True, household=hid, households=_hs['list'],
               changes=data['log'][-10:][::-1])
    # The restart flow (4 Dec): what waits for each agent to restart, and how a restart from the page is going.
    out['waiting'] = _perm.waiting_of(out)
    out['restart'] = {n: perm_job(n) for n in _PERM_JOBS if n in _PERM_SHOWN[hid]}
    out['editable'] = any((c.get('edit') or {}).get('options') for ar in out['areas'] for ab in ar['abilities'] for c in ab['cells'].values())
    # 7 Dec: a table that cannot be read (PUT {reset, unreadable: 'copy' | 'lost'}), as permissions.view says it.
    _how = _pt.state(_PERM_ENV, hid)
    if _how:
        if _how == 'lost':
            out.update(_perm.derive(_PERM_AGENTS, _PERM_SHOWN[hid], _PERM_ENV, {'gary': {'logos_net_example_org_443': {}}},
                                    levels={n: dict(_pt.CLOSED) for n in _PERM_SHOWN[hid]}, waiting={}))
            for _a in out['agents']: _a['yours'] = _a['name'] in ('gary', 'household')
        out.update(table={'state': _how, 'message': _perm.UNREADABLE[_how]}, editable=False, waiting=[])
    return out
# A restart in this fake takes two looks (GET …/restart): "restarting", then over. checks/permissions_restart.mjs says
# how it should go with PUT {reset, busy: [agents in the middle of a reply], fail: [agents that do not come back]}.
# Routines stop and come back at once (no restart), unless the agent is among PUT {reset, stopped: [...]}: then they wait.
_PERM_JOBS, _PERM_BUSY, _PERM_FAIL, _PERM_STOPPED = {}, set(), set(), set()
def perm_job(name):
    j = _PERM_JOBS[name]
    return {k: j[k] for k in ('state', 'message', 'seconds', 'lines', 'reason') if k in j} | ({'can_cancel': True} if j['state'] == 'waiting' else {})
def perm_cancel(body):          # 7 Dec: a wait for idle can be stopped (permission_restart.handle_cancel)
    j = _PERM_JOBS.get(body.get('agent'))
    if not j or j['state'] != 'waiting': return 409, {'error': 'nothing_waiting', 'message': 'Nothing is waiting for that agent to be idle.'}
    del _PERM_JOBS[body.get('agent')]      # not a failure: nothing of it is kept, and the page goes back to what waits
    return 200, {'state': 'idle', 'cancelled': True, 'message': 'Stopped waiting. Nothing was restarted, and the changes are still waiting.'}
def perm_restart(body):
    name, hid = body.get('agent'), body.get('household') or 'household'
    w = next((x for x in perm_grid(hid)['waiting'] if x['agent'] == name), None)
    if not w: return 409, {'error': 'nothing_waiting', 'message': 'Nothing is waiting for that agent to restart.'}
    if name in _PERM_BUSY and not body.get('when_idle'):
        return 409, {'error': 'agent_busy', 'message': f"{w['display_name']} is in the middle of a reply, so it was not restarted. It can be restarted as soon as it is idle."}
    _PERM_JOBS[name] = {'state': 'waiting' if name in _PERM_BUSY else 'restarting', 'seconds': 1, 'lines': [], 'looks': 0, 'n': len(w['changes']), 'shown': w['display_name'],
                        'message': f"Waiting for {w['display_name']} to be idle…" if name in _PERM_BUSY else f"Restarting {w['display_name']} with the new permissions: about a minute without replies."}
    return 202, perm_job(name)
def perm_restart_get(name):
    j = _PERM_JOBS.get(name)
    if not j: return {'state': 'idle'}
    if j['state'] in ('waiting', 'restarting'):
        j['looks'] += 1; j['seconds'] += 2
        if j['looks'] >= 2 and name in _PERM_FAIL:
            j.update(state='failed', reason='failed', message=f"{j['shown']} did not come back with the changes, so Logos set it up again as it was. The changes are still waiting. Why: dev: the sandbox did not get ready")
        elif j['looks'] >= 2:
            _pt.note_built(_PERM_ENV, name)
            j.update(state='done', message=f"{j['shown']} is back. " + ('1 change is' if j['n'] == 1 else f"{j['n']} changes are") + ' now in force.')
    return perm_job(name)
def perm_discard(body):
    name, hid = body.get('agent'), body.get('household') or 'household'
    w = next((x for x in perm_grid(hid)['waiting'] if x['agent'] == name), None)
    if not w: return 200, {**perm_grid(hid), 'done': []}
    return perm_put({'household': hid, 'changes': [{'agent': name, 'cell': c['cell'], 'level': c['from']} for c in w['changes']]})
def perm_put(body):
    hid = body.get('household') or 'household'
    if body.get('reset'):
        _PERM_JOBS.clear(); _PERM_BUSY.clear(); _PERM_FAIL.clear(); _PERM_STOPPED.clear()
        _PERM_BUSY.update(body.get('busy') or []); _PERM_FAIL.update(body.get('fail') or [])
        _PERM_STOPPED.update(body.get('stopped') or [])
        _file = _pt.folder(_PERM_ENV) / f'{hid}.json'
        _file.unlink(missing_ok=True)           # (one made unreadable below is not saved over: taken away first)
        _pt.save(_PERM_ENV, hid, {'agents': {}, 'log': []})
        if body.get('unreadable'):              # 'copy': a lowered cell in its last good copy; 'lost': no copy at all
            _pt.save(_PERM_ENV, hid, {'agents': {'gary': {'calendar.own_write': 'none'}}, 'log': []})
            _file.write_text('{"agents": {"gary"')
            if body['unreadable'] == 'lost':
                for _s in ('.json.good', '.json.bak'): _file.with_suffix(_s).unlink(missing_ok=True)
        return 200, perm_grid(hid)
    if _pt.state(_PERM_ENV, hid):
        return 502, {'error': 'not_applied', 'message': 'Nothing was changed: the permissions of this household could not be read.'}
    grid = perm_grid(hid)
    data = _pt.load(_PERM_ENV, hid)
    try:
        steps = _perm.plan(grid, body.get('changes') if isinstance(body.get('changes'), list) else [body], data['agents'])
    except _perm.Refusal as e:
        return 400, {'error': 'refused', 'message': str(e)}
    done = [e for s in steps for e in [_pt.put(data, s['agent'], s['cell'], s['level'], s['base'], 'gary')] if e]
    _pt.save(_PERM_ENV, hid, data)
    # As the gateway (permissions.sync_routines): the running agent's routines are matched at once.
    for _n in sorted({e['agent'] for e in done} - _PERM_STOPPED):
        _role = _perm.role_of(_PERM_AGENTS[_n])
        _d = _pt.load(_PERM_ENV, hid)
        _was = set(_pt.shape(_pt.routine_levels(_d, _n), _role)['jobs'])
        _now = set(_pt.shape((_d.get('agents') or {}).get(_n), _role)['jobs'])
        _pt.note_routines(_PERM_ENV, _n)
        for _job, _state in [(j, 'paused') for j in sorted(_now - _was)] + [(j, 'back') for j in sorted(_was - _now)]:
            _e = next((e for e in done if e['agent'] == _n and e['cell'] in {c for j, c, _a, _w in _pt.JOB_CELLS if j == _job}), None)
            if _e: _e['routine'] = {'job': _job, 'name': _pt.JOB_NAMES[_job], 'state': _state}
    out = perm_grid(hid)
    still = {(w['agent'], c['cell']): c['kind'] for w in out['waiting'] for c in w['changes']}
    for e in done:
        if (e['agent'], e['cell']) in still: e['waits'] = still[(e['agent'], e['cell'])]
    return 200, {**out, 'done': done, 'applied': 'applied'}
FAKE['/api/v2/permissions'] = perm_grid()
# Settings › Permissions › How turns start (gateway/turn_origin.py counts): made-up turns of the last week, in the log's own words.
from gateway import turn_origin as _to
import time as _time
_NOW = _time.time()
_ORIGIN_TURNS = (('gary', 'person', '', '', (1, 5, 30, 60)), ('gary', 'job', '', 'consolidate', (3, 27)), ('gary', 'job', '', 'my-own-job', (50,)),
                 ('gary', 'unknown', 'replayed', '', (2,)), ('gary', 'unknown', 'matrix_down', '', (40,)), ('gary', 'speaker', '', '', (6, 7)),
                 ('household', 'person', '', '', (4, 8, 9, 70)), ('household', 'speaker', '', '', (1, 2, 3, 10, 80)), ('household', 'routine', '', '', (11,)),
                 ('household', 'job', '', 'morning-briefing', (20, 44, 68)), ('household', 'job', 'changed', 'other', (15,)), ('household', 'unknown', 'no_event', '', (12, 100)),
                 ('bela', 'person', '', '', (30,)), ('bela', 'agent', '', '', (31,)))
_ORIGIN_ROWS = [{'at': _NOW - 3600 * h_, 'agent': a_, 'origin': o_, 'platform': 'matrix', 'turn': f'turn-{k_}-{i_}', 'why': w_, 'job': j_,
                 'named': 'morning-briefing' if w_ == 'changed' else '',
                 'how': ('words', 'words', 'recent', 'again', 'reaction')[i_ % 5] if o_ == 'person' and a_ != 'bela' else 'reaction' if o_ == 'person' else ''}
                for k_, (a_, o_, w_, j_, hours) in enumerate(_ORIGIN_TURNS) for i_, h_ in enumerate(hours)]
FAKE['/api/v2/permissions/origins'] = _to.counts([_to.clean(r) for r in _ORIGIN_ROWS], [(n, _PERM_AGENTS[n]['display_name']) for n in ('gary', 'household', 'bela')], _NOW)
# As handle_origins adds them: the words for Logos's own jobs (dashboard_api.JOB_LABELS).
FAKE['/api/v2/permissions/origins']['job_labels'] = {'consolidate': 'Tidy the brain (nightly)', 'morning-briefing': 'Morning briefing (weekdays)'}
# Settings › Who can see what (4 Dec): the signed-in person's own setup, as gateway/visibility_api.py answers it, with
# the real table of who can see what (gateway/visibility_facts.py COLUMNS × ROWS, standard library only).
# The cells a setting decides come from gateway/visibility_live.py, worked out from a made-up configuration (the agents,
# the household with Béla as its admin, Gary's two added calendars, Football shared with Béla) by the same functions the
# services use.
from gateway import visibility_facts as _vf_facts, visibility_live as _vf_live, households as _vf_hh, calendar_host as _vf_ch
import tempfile as _vf_tmp
_VF_DIR = _vf_tmp.mkdtemp(prefix='logos-ui-visibility-')
_VF_ENV = {'HOME': _VF_DIR, 'XDG_CONFIG_HOME': os.path.join(_VF_DIR, 'config'), 'LOGOS_HOME': os.path.join(_VF_DIR, 'logos')}
_VF_AGENTS = {
    'gary': {'display_name': "Gary's agent", 'owners': ['gary'], 'calendar': {'enabled': True, 'person': 'gary'},
             'mail': {'enabled': True, 'person': 'gary'}, 'advisor': {'enabled': True, 'person': 'gary'}},
    'bela': {'display_name': "Béla's agent", 'owners': ['bela'], 'calendar': {'enabled': True, 'person': 'bela'},
             'mail': {'enabled': True, 'person': 'bela'}},
    'household': {'display_name': 'Household agent', 'role': 'household', 'owners': ['gary', 'bela'],
                  'calendar': {'enabled': True, 'free_busy': {'gary': 'Gary', 'bela': 'Béla'}}}}
_vf_hh.write(_VF_ENV, {'households': [{'id': 'household', 'name': 'Home', 'agent': 'household', 'addons': {}, 'admins': ['bela']}], 'people': {}})
os.makedirs(os.path.dirname(_vf_ch.extras_file(_VF_ENV)), exist_ok=True)
with open(_vf_ch.extras_file(_VF_ENV), 'w') as _f:
    json.dump({'gary': [{'key': 'football-ab12', 'name': 'Football', 'shared_with': ['bela']}, {'key': 'gym-cd34', 'name': 'Gym'}]}, _f)
_VF_SETUP = _vf_live.Setup('gary', _VF_AGENTS, {n: a['owners'] for n, a in _VF_AGENTS.items()}, _VF_ENV,
                           {'gary': 'Gary', 'bela': 'Béla'}, ['gary'], True)
FAKE['/api/v2/me/visibility'] = {
    'me': {'username': 'gary', 'display_name': 'Gary', 'is_admin': True}, 'admins': ['Gary'], 'you_manage': True,
    'columns': _vf_facts.COLUMNS, 'rows': _vf_live.apply(_vf_facts.page_rows({_c: 'household' for _c in (
        'permissions_edit', 'voice_tuning', 'agents_all', 'sites_all', 'advisor_budgets', 'people_view', 'household_admins')} | {'metrics': 'logos', 'people': 'logos', 'roles': 'logos', 'password_reset': 'logos'}),
        _vf_live.live_cells(_VF_SETUP)),
    'household_admins': ['Béla'], 'you_household_admin': False, 'others_agents': ["Béla's agent"],
    'agents': [{'name': 'gary', 'display_name': "Gary's agent", 'household': False, 'own': True, 'shared_with': []},
               {'name': 'household', 'display_name': 'Household agent', 'household': True, 'own': False, 'shared_with': ['Béla']}],
    'household': {'name': 'Home', 'others': ['Béla'], 'walls': True},
    'email': {'mailboxes': 1, 'kinds': ['outlook'], 'drafts': 0, 'agent': "Gary's agent"},
    'voice': {'enrolled': True, 'state': 'learning'}, 'advisor': {'on': True}, 'alerts': {'private': True},
    'calendar': {'has': True, 'mine': [{'name': 'Football', 'shared_with': ['Béla'], 'agents_too': []},
                                       {'name': 'Gym', 'shared_with': [], 'agents_too': []}],
                 'shared_with_you': [{'name': 'Choir', 'owner': 'Béla'}]},
}
# Settings › Energy budget (F52): the energy budget on, so its page is drawn in full (checks/settings_consistency.mjs);
# checks/calendar_energy.mjs answers it for itself, starting off.
_EN_RULES = {'week': {'on': True, 'n': 3}, 'row': {'on': True, 'n': 2}, 'evenings': {'on': True, 'n': 2}, 'weekend': {'on': False, 'n': 1},
             'quiet': {'on': False, 'n': 1}, 'heavy': {'on': True, 'n': 2}, 'recovery': {'on': True, 'n': 1}, 'long': {'on': True, 'n': 4}}
_EN_WEIGHTS = {'friends_out': 'normal', 'friends_home': 'normal', 'date': 'light', 'call': 'light', 'work': 'normal', 'errand': 'none', 'big': 'heavy'}
FAKE['/api/v2/me/energy'] = {'on': True, 'checkin': False, 'rules': _EN_RULES, 'weights': _EN_WEIGHTS,
  'defaults': {'on': False, 'checkin': False, 'rules': _EN_RULES, 'weights': _EN_WEIGHTS},
  'limits': {'week': [1, 14], 'row': [1, 7], 'evenings': [0, 5], 'weekend': [1, 2], 'quiet': [0, 4], 'heavy': [1, 4], 'recovery': [1, 3], 'long': [2, 8]},
  'suggestion': None, 'members': [{'key': 'alex', 'name': 'Alex'}], 'person': 'alex'}
# Models (28 Nov): the agents' model on llama-swap, with the PC's live numbers (gateway/model_server_metrics.live).
_SWAP_MODEL = 'qwen/qwen3.6-35b-a3b'
def _who_agent(name, shown, mins):   # 15 Dec: Manage's "Who answers" strip needs agents to be seen (a long model name, "9 minutes ago")
    import datetime as _dt
    last = (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(minutes=mins)).isoformat()
    return {'name': name, 'display_name': shown, 'test': False, 'now': {'kind': 'local', 'label': 'Local model'},
            'current': {'kind': 'local', 'provider': 'local', 'model': 'qwen/qwen3.6-35b-a3b', 'last_call': last, 'since': last}, 'fallbacks': []}
FAKE['/api/v2/models'] = {'month': 'November', 'paid_providers': [], 'all_agents': True, 'total': None,
  'agents': [_who_agent('gary', "Gary's agent", 9), _who_agent('bela', "Béla's agent", 9), _who_agent('household', 'Household agent', 120)],
  'status': {'model_server': {'up': True, 'ready': True, 'loaded': [{'model': _SWAP_MODEL, 'context': 135168}], 'wanted': [_SWAP_MODEL]},
             'services': [{'name': 'Model gateway', 'up': True, 'what': 'passes every model call on, enforces limits'}, {'name': 'Model guard', 'up': True, 'what': 'refuses at once when the model server is off'},
                          {'name': 'Voice', 'up': True, 'what': 'voice notes to text'}, {'name': 'Noticeboard', 'up': True, 'what': 'messages between agents'},
                          {'name': 'Dashboard', 'up': True, 'what': 'this page and web chat'}], 'sandboxes': {}}}
# 4 Dec: one reply at a time; the PC still reports 3 slots (the warning), two in line, each agent's context.
# 8 Dec: what has the model now, who waits and what held it lately (gateway/ui/model-queue.js); POST /__queue sets it.
FAKE['/api/v2/models/queue'] = {'known': True, 'off': False, 'one_at_a_time': True, 'names': True, 'can_stop': True,
  'running': [{'id': 7, 'key': 7, 'who': 'scheduled', 'agent': 'Household', 'seconds': 95, 'phase': 'reading', 'est_tokens': 34700, 'waited_s': 0}],
  'waiting': [{'id': 8, 'key': 8, 'who': 'speaker', 'agent': 'Household', 'seconds': 3, 'est_tokens': 9000}, {'id': 9, 'key': 9, 'who': 'person', 'agent': "Gary's agent", 'seconds': 200, 'est_tokens': 35000}],
  'recent': [{'key': 6, 'who': 'person', 'agent': "Gary's agent", 'ended': int(datetime.datetime.now().timestamp()) - 120, 'seconds': 8.7, 'first_s': 1.2, 'waited_s': 84.8, 'status': 200},
             {'key': 5, 'who': 'scheduled', 'agent': 'Household', 'ended': int(datetime.datetime.now().timestamp()) - 200, 'seconds': 127.1, 'first_s': 119.0, 'waited_s': 0, 'status': 200}]}
FAKE['/api/v2/models/queue'].update({'parked_n': 0, 'parked_kinds': {'message': 0, 'job': 0, 'noticeboard': 0}, 'parked': [], 'parked_more': 0})   # gateway/waiting_work.py
_QUEUE_START, QUEUE_STOPPED = json.dumps(FAKE['/api/v2/models/queue']), []
FAKE['/api/v2/models/local'] = {'can_change': True, 'queue': {'waiting': 2, 'running': 1, 'slots': 1, 'server_slots': 3,
                                                       'line': [{'who': 'speaker', 'seconds': 3}, {'who': 'scheduled', 'seconds': 200}]},
  'speed': {'alone': {'replies': 12, 'median_seconds': 9.5, 'median_tokens_per_s': 64}, 'shared': {'replies': 0}, 'queued': 1, 'longest_wait_s': 4},
  'servers': [{'server': '192.0.2.10:8080', 'up': True, 'kind': 'llama-swap', 'downloaded': 1, 'advice': [],
    'checks': [{'level': 'warn', 'text': "The model PC still runs 3 slots: set --parallel 1 in config.yaml and Restart the model, "
                                         "so the window isn't split. Logos runs one reply at a time either way."}],
    'hardware': {'gpu': 'RTX 4080 Super', 'vram_gb': 16},
    'want': {_SWAP_MODEL: {'agents': ['gary', 'household'], 'uses': 65536, 'load': 135168}},
    'loaded': [{'key': _SWAP_MODEL, 'name': _SWAP_MODEL, 'quantization': 'Q4_K_M', 'size_gb': 21.2, 'params': '', 'max_context': 135168, 'moe': True,
      'server': 'llama-swap',
      'contexts': [{'agent': 'gary', 'gets': 101376, 'runs': 101376, 'fixed': False, 'restart': False},
                   {'agent': 'household', 'gets': 101376, 'runs': 118784, 'fixed': False, 'restart': True}],
      'instances': [{'id': _SWAP_MODEL, 'context_length': 135168, 'parallel': 3, 'flash_attention': True, 'offload_kv_cache_to_gpu': True,
                     'kv_cache_type': 'q8_0', 'n_cpu_moe': 25, 'eval_batch_size': 2048}],
      'live': {'gpu': {'name': 'NVIDIA GeForce RTX 4080 SUPER', 'memory_used_bytes': 15891169280, 'memory_total_bytes': 17171480576,
                       'util_percent': 35, 'temperature_celsius': 61, 'power_watts': 180.5},
               'metrics_on': True, 'prompt_tokens_per_s': 2450.0, 'generation_tokens_per_s': 64.0, 'prompt_cache_hit_ratio': 0.75,
               'requests_processing': 1, 'requests_deferred': 0}}]}]}
# Models › Local vs cloud (28 Nov): made-up figures from gateway/local_cost.Ledger.summary (Haiku cheaper than the
# electricity today; Sonnet and Opus dearer). checks/local_vs_cloud.mjs.
# Models › Model PC (7 Dec, gateway/model_pc.py view): the PC's models kept in Logos, and what its watcher last
# said. Made-up paths. checks/model_pc.mjs changes it: /__model_pc {reset|set} puts it back or sets fields.
def _model_pc():
    lib = r'C:\models\example'
    one = lambda mid, **kw: {'id': mid, 'model': lib + r'\Model-A-Q4_K_M.gguf', 'mmproj': lib + r'\mmproj-Model-A.gguf', 'window': 135168,
                             'parallel': 1, 'gpu_layers': 99, 'n_cpu_moe': 25, 'kv_cache': 'q8_0', 'thinking': 'default', **kw}
    return {'linked': True, 'since': 1796500000, 'revision': 'aaaa', 'heard': True, 'seen_at': _time.time() - 6, 'applied': True,
            'running': True, 'game': '', 'error': '', 'watcher': '4', 'watcher_served': '4', 'watcher_state': '', 'watcher_error': '',
            'notify': True, 'notice_error': '', 'task_error': '',
            'models': [one('example/model-a'), one('example/model-a-low', thinking='low')],
            'files': [{'path': lib + r'\Model-A-Q4_K_M.gguf', 'size': 21 * 2**30}, {'path': lib + r'\mmproj-Model-A.gguf', 'size': 9 * 2**28},
                      {'path': lib + r'\Model-B-Q4_K_M.gguf', 'size': 17 * 2**30}, {'path': lib + r'\mmproj-Model-B.gguf', 'size': 9 * 2**28}],
            'games': ['ExampleCraft'], 'not_games': [], 'running_now': ['ExampleShooter', 'ExampleBrowser', 'ExampleCraft'],
            'running_now_at': _time.time() - 120, 'look': 0,
            # 7 Dec: what the PC counted as games (watcher 7 names the running ones; Logos remembers the last 20 seen).
            'running_games': ['ExampleShooter'], 'seen_games': [{'name': 'ExampleShooter', 'at': _time.time() - 120, 'how': 'folder'},
              {'name': 'ExampleCraft', 'at': _time.time() - 3600, 'how': 'name'}, {'name': 'ExampleQuest-Win64-Shipping', 'at': _time.time() - 7200, 'how': 'folder'}],
            'downloads': [],
            # 11 Dec: what the PC's watcher read of the machine (gateway/model_fit.py hardware); _pc_derive works out
            # from it how each model fits, and the order of the shelf, with the real functions.
            'hardware': {'gpus': [{'name': 'Example Graphics 16', 'memory': 16 * 2**30 - 2**24, 'free': 2 * 2**30}], 'memory': 64 * 2**30 - 2**27,
                         'disk_free': 412 * 2**30, 'threads': 24},
            'choices': {'thinking': ['default', 'off', 'low', 'high', 'xhigh'], 'kv_cache': ['f16', 'q8_0', 'q4_0']}}
# The models on offer (made up), in the order Logos keeps them: (id, name, file GB, picture GB, window, what for).
_SHELF = [('example/model-c', 'Model C', 36, 1, 135168, ['everyday']), ('example/model-s', 'Model S', 4, 1, 65536, ['small']),
          ('example/model-m', 'Model M', 8, 1, 65536, ['everyday', 'small']), ('example/model-xl', 'Model XL', 90, 0, 135168, ['everyday'])]
_SHELF_EXPERTS = {'example/model-c'}     # 11 Dec: the mixtures of experts of the shelf (in the gateway: an entry whose settings have n_cpu_moe)
import importlib.util as _ilu
_fs = _ilu.spec_from_file_location('model_fit', os.path.join(REPO, 'gateway/model_fit.py')); FIT = _ilu.module_from_spec(_fs); _fs.loader.exec_module(FIT)
def _pc_derive(v):
    """The parts of the view Logos works out (gateway/model_pc.py shelf, model_facts), from the fields a check set."""
    if not v.get('linked'): v['hardware'] = None            # a PC that never called has said nothing
    hw = v.get('hardware')
    sizes = {f['path'].lower(): f['size'] for f in v.get('files') or []}
    here = sorted(sizes.get(m['model'].lower(), 0) for m in v.get('models') or [] if m.get('model'))
    need, rows = v.get('need'), []          # 11 Dec: the window the household's agents need (gateway/model_stats.py); a check sets it
    for mid, name, gb, pic, window, what in _SHELF:
        size, picture = gb * 2**30, pic * 2**30
        rows.append({'id': mid, 'name': name, 'note': 'For a graphics card with 16 GB.', 'size': size + picture, 'have': any(m.get('id') == mid for m in v.get('models') or []),
                     'repo': 'example/' + name.replace(' ', '-') + '-GGUF', 'quant': 'Q4_K_M', 'window': window, 'sees_photos': bool(pic), 'tier': 16,
                     'for': what + (['photos'] if pic else []), 'fit': FIT.rate(size, picture, window, hw, here=here, download=size + picture, experts=mid in _SHELF_EXPERTS),
                     'window_mark': FIT.window_mark(window, need)})
    if hw is not None:
        order = {r['id']: i for i, r in enumerate(rows)}
        rows.sort(key=lambda r: (r['window_mark'] == 'small', FIT.sort_key(r['fit'], order[r['id']])))
    v['catalogue'] = rows
    # 11 Dec: the first model of a newly linked PC (gateway/model_pc.py first_offer); a check sets 'waited' (seconds since the PC's first call).
    v['first'] = None if not v.get('linked') or v.get('models') or v.get('downloads') else {**FIT.first_offer(rows, hw is not None, v.get('waited')), 'wanted': bool(v.get('first_wanted'))}
    v['facts'] = {}
    for m in v.get('models') or []:
        size, pic = sizes.get(str(m.get('model') or '').lower()), sizes.get(str(m.get('mmproj') or '').lower(), 0)
        v['facts'][m['id']] = {'size': size + pic if size else None,
                               'fit': FIT.rate(size, pic, m.get('window') or 0, hw, kv_cache=m.get('kv_cache') or 'q8_0', experts=m.get('n_cpu_moe') is not None) if size else {'code': 'unknown', 'words': FIT.WORDS['unknown']},
                               'window_mark': FIT.window_mark(m.get('window') or 0, need)}
    v['need'] = need
    return v
# Download a model › the lists and the search (gateway/model_browse.py), made up; checks/model_find.mjs.
_FOUND = [{'repo': 'example/Tiny-4B-GGUF', 'downloads': 1234567, 'likes': 10, 'sees_photos': True},
          {'repo': 'other/Small-1B-GGUF', 'downloads': 4200, 'likes': 1, 'sees_photos': False}]
def model_find_api(query, v):
    q = {k: vals[0] for k, vals in urllib.parse.parse_qs(query).items()}
    if q.get('shelf'): return 200, {'downloads': {'example/Model-M-GGUF': 2100000, 'example/Model-C-GGUF': 52000}}
    if q.get('browse'):
        if q['browse'] not in ('everyday', 'photos', 'small', 'popular'): return 400, {'error': 'That list is not one Logos reads.'}
        rows = {'photos': _FOUND[:1], 'small': _FOUND[1:], 'popular': [{'repo': 'example/Rising-12B-GGUF', 'downloads': 88000, 'likes': 4, 'sees_photos': False}] + _FOUND}
        return 200, {'results': rows.get(q['browse'], _FOUND)}
    if q.get('repo'):
        G = 2**30; hw = v.get('hardware'); sizes = {f['path'].lower(): f['size'] for f in v.get('files') or []}
        here = sorted(sizes.get(m['model'].lower(), 0) for m in v.get('models') or [] if m.get('model'))
        models = [{'file': 'Tiny-4B-Q3_K_M.gguf', 'size': 2 * G, 'quant': 'Q3_K_M', 'in_parts': False}, {'file': 'Tiny-4B-Q4_K_M.gguf', 'size': int(2.5 * G), 'quant': 'Q4_K_M', 'in_parts': False},
                  {'file': 'Tiny-4B-Q6_K.gguf', 'size': int(3.5 * G), 'quant': 'Q6_K', 'in_parts': False}, {'file': 'Tiny-4B-Q8_0.gguf', 'size': 4 * G, 'quant': 'Q8_0', 'in_parts': False},
                  {'file': 'Tiny-4B-Q8_0-00001-of-00002.gguf', 'size': 4 * G, 'quant': 'Q8_0', 'in_parts': True}, {'file': 'Tiny-4B-BF16.gguf', 'size': 90 * G, 'quant': 'BF16', 'in_parts': False}]
        window = ((v.get('models') or [{}])[0]).get('window') or 135168
        raised = bool(v.get('need')) and v['need']['window_min'] > window
        if raised: window = v['need']['window_min']
        for m in models: m['fit'] = FIT.rate(m['size'], G, window, hw, here=here, download=m['size'] + G)
        first = FIT.recommend(models, lambda m: m['fit'])
        for m in models: m['recommended'] = m['file'] in first
        return 200, {'repo': q['repo'], 'models': models, 'pictures': [{'file': 'mmproj-Tiny-4B-BF16.gguf', 'size': G}], 'window': window, 'picture_size': G, 'here': here, **({'raised': True} if raised else {})}
    if q.get('q') == 'nothing': return 200, {'results': []}
    return 200, {'results': _FOUND}
MODEL_PC = {'v': None, 'asked': []}
# Models › Testing ground (7 Dec, gateway/testing_ground.py view): off, no candidate, one night in the history.
# Models › Manage, "All agents' model" (gateway/agents_model.py): three agents on Model A; a POST switches them, and
# each GET after it moves the restarts one step on. checks/agents_model.mjs: /__agents_model {set} puts it back.
import time
def _agents_model():
    return {'current': 'example/model-a', 'mixed': False, 'server_up': True,
            'choices': [{'id': 'example/model-a', 'loaded': True, 'vision': True}, {'id': 'example/model-b', 'loaded': False, 'vision': True}],
            'agents': [{'name': 'gary', 'display_name': "Gary's agent", 'model': 'example/model-a', 'fixed': ''},
                       {'name': 'bela', 'display_name': "Béla's agent", 'model': 'example/model-a', 'fixed': ''},
                       {'name': 'household', 'display_name': 'Household agent', 'model': 'example/model-a', 'fixed': ''}],
            'job': None}
AM = {'v': _agents_model(), 'asked': []}
def agents_model_api(method, body):
    v = AM['v']
    if method == 'POST':
        AM['asked'].append(body)
        if body.get('model') not in [c['id'] for c in v['choices']]:
            return 400, {'error': 'That model is not on the model server. Pick one from the list.'}
        v['current'] = body['model']
        for a in v['agents']: a['model'] = body['model']
        v['job'] = {'state': 'restarting', 'to': body['model'], 'by': 'gary', 'started': time.time(), 'finished': None,
                    'agents': {a['name']: 'waiting until idle' for a in v['agents']}}
        return 202, v
    job = v.get('job')
    if job and job['state'] != 'done':
        left = [n for n, st in job['agents'].items() if st != 'switched']
        if left: job['agents'][left[0]] = 'switched' if job['agents'][left[0]] == 'restarting' else 'restarting'
        if all(st == 'switched' for st in job['agents'].values()): job.update(state='done', finished=time.time())
    return 200, v

# checks/testing_ground.mjs changes it: /__testing_ground {set} puts it back with fields set (a proposal, say).
def _testing_ground():
    night = {'id': 'n1', 'night': '2026-11-29', 'started': '2026-11-30T01:00', 'ended': '2026-11-30T05:40', 'outcome': 'ran',
             'current': 'example/model-a', 'candidates': ['example/model-b', 'example/model-a-low'], 'rounds': 2, 'builds': ['b7100-0abc123'],
             'build_changed': True, 'notes': [],
             'results': {'example/model-a': ['2026-11-30_0100_example-model-a.json'], 'example/model-b': ['2026-11-30_0215_example-model-b.json']},
             'verdict': {'outcome': 'keep', 'models': {
                 'example/model-a': {'rate': 0.91, 'runs': 3, 'run_rates': [0.88, 0.91, 0.94], 'spread': 0.06, 'write_tps': 65.2, 's_task': 12.5, 'plumbing': {'raw_tool_calls': 0, 'timeouts': 0}},
                 'example/model-b': {'rate': 0.85, 'runs': 3, 'run_rates': [0.8, 0.86, 0.89], 'spread': 0.09, 'rate_understood': 0.9, 'write_tps': 55.1, 's_task': 14.0, 'plumbing': {'raw_tool_calls': 3, 'timeouts': 1}},
                 'example/model-a-low': {'rate': 0.89, 'runs': 3, 'run_rates': [0.86, 0.89, 0.92], 'spread': 0.06, 'write_tps': 98.0, 's_task': 9.1, 'plumbing': {'raw_tool_calls': 0, 'timeouts': 0}}},
                 'candidates': {'example/model-b': {'meets': False, 'better': False, 'faster': False, 'speedup': 0.89, 'noise': 0.09, 'within_noise': True, 'few_runs': False, 'why': []},
                                'example/model-a-low': {'meets': False, 'better': False, 'faster': False, 'speedup': 1.37, 'noise': 0.06, 'within_noise': True, 'few_runs': False, 'why': []}},
                 'not_counted': {'noticeboard': 'crashed 2 times'},
                 'summary': 'Keep the current model. example/model-b: filing 68% vs 95%, tool calls not understood: 3; not counted: noticeboard (crashed 2 times)'}}
    skipped = {'id': 'n0', 'night': '2026-11-22', 'started': '2026-11-23T01:00', 'outcome': 'skipped', 'reason': 'the AI computer was busy',
               'current': 'example/model-a', 'candidates': ['example/model-b'], 'results': {}, 'builds': [], 'notes': []}
    return {'settings': {'on': False, 'candidates': [], 'night': 6, 'start': '01:00', 'end': '06:00', 'rounds': 2, 'nights': [6], 'suites': [],
                         'as_good': 95, 'faster': 1.5, 'better_by': 3, 'not_slower': 0.6, 'tonight': '', 'alone': True}, 'switched': None, 'tonight': False,
            'suites_all': ['writes', 'brain', 'noticeboard', 'judgement', 'about_me', 'mail', 'speed', 'filing', 'long_chat', 'nightly_tidy', 'group_chat'],
            'current': 'example/model-a', 'offered': ['example/model-a-low', 'example/model-b'],
            'days': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'], 'next': None,
            'window': 'Sunday night, 01:00 to 06:00', 'running': False, 'proposal': None, 'history': [night, skipped]}
TG_PROPOSAL = {'id': 'p1', 'state': 'open', 'night': '2026-12-06', 'made_at': 1796600000, 'current': 'example/model-a', 'candidate': 'example/model-b',
               'title': 'Switch the agents to example/model-b?', 'summary': 'example/model-b meets the bar: 95% vs 91%, replies 1.62x as fast',
               'changes': {'agents_model': {'from': 'example/model-a', 'to': 'example/model-b'},
                           'pc_settings': {'window': 135168, 'parallel': 1, 'thinking': 'default', 'gpu_layers': 99, 'n_cpu_moe': 25, 'kv_cache': 'q8_0', 'mmproj': 'x.gguf'},
                           'needed': [{'id': 'guard-reasoning-levels', 'what': 'Thinking levels mapped to the ones it takes', 'where': 'gateway/model_guard.py'}],
                           'no_longer_needed': [{'id': 'guard-presence-penalty', 'what': 'Presence penalty 1.5 against repeating itself', 'where': 'gateway/model_guard.py'}],
                           'measure_again': [{'id': 'image-tokens', 'what': 'A picture counts as 1,600 tokens', 'where': 'gateway/model_guard.py'}]}}
TG = {'v': None, 'asked': []}
# Models › Manage › Model fixes (15 Dec, gateway/model_profiles.py view): the repo's profiles, Qwen3.6 in use, a Qwen4 copy a
# candidate. checks/model_fixes.mjs: /__model_fixes {fail} puts it back (and makes the next switch fail); GET lists the switches.
MF = {'v': None, 'asked': [], 'fail': False}
def _model_fixes(): return json.load(open(os.path.join(HERE, 'model-fixes.json')))
def model_fixes_api(method, p, body):
    if MF['v'] is None: MF['v'] = _model_fixes()
    if method == 'GET': return 200, MF['v']
    m = re.match(r'^/api/v2/models/profiles/([^/]+)/fixes/([^/]+)$', p)
    if not m: return 404, {'error': 'no such route'}
    MF['asked'].append({'profile': m.group(1), 'fix': m.group(2), 'on': body.get('on')})
    if MF['fail']: return 500, {'error': 'Saved, but the guard did not get it: it takes it at the next deploy.'}
    prof = next((x for x in MF['v']['profiles'] if x['id'] == m.group(1)), None)
    fix = next((f for f in (prof or {}).get('fixes', []) if f['id'] == m.group(2)), None)
    if fix is None: return 404, {'error': 'There is no such fix.'}
    fix['on'] = bool(body.get('on'))
    if fix['on'] != fix['default_on']: fix['changed'] = {'at': 1797336000, 'by': 'gary'}
    else: fix.pop('changed', None)
    _can_reprove(fix)
    return 200, MF['v']
def _can_reprove(f):
    """As model_improvement.can_reprove: on, doubtful in use, not waiting for a proof already."""
    if 'use' in f or 'can_reprove' in f:
        f['can_reprove'] = bool(f.get('on') and (f.get('use') or {}).get('verdict') == 'doubtful' and not (f.get('proof') or {}).get('state') == 'approved')
# Model improvement (15 Dec, gateway/model_improvement.py): /__model_fixes {improvement: true} turns it on in the page's data,
# with two proposed fixes and a last review; POST /api/v2/models/proposals/<id> {decide} answers one (fail: 500).
MF_REVIEW = {'on': True, 'backend': 'claude-code', 'last_review': {'at': 1797400800, 'backend': 'claude-code', 'patterns': 4,
             'proposed': 2, 'night': '2026-12-15-now-1111', 'needs_building': 2}}
MF_PROPOSED = {
    'qwen4': [{'id': 'rv-1', 'profile': 'qwen4', 'kind': 'settings', 'does': 'sampling', 'fix': 'guard-sampling-qwen4',
               'settings': {'thinking': {'temperature': 0.8}}, 'models': [], 'model': 'example/model-b', 'name': 'Cooler sampling while thinking',
               'what': 'The model guard gives Qwen4 temperature 0.8 while thinking', 'why': 'its thinking wandered on long checks',
               'reasoning': 'A lower temperature keeps long thinking on track; expect judgement to improve.',
               'pattern': {'title': 'Thinking wanders on long checks', 'verdict': 'setup', 'setup_part': 'sampling', 'confidence': 0.6,
                           'checks': ['judgement/some_check'], 'evidence': ['two judgement checks ran to the token limit']}}],
    # 18 Dec: a candidate's setting on the model PC (kind pc_config), in its model's profile panel
    'qwen4-pc': [{'id': 'rv-3', 'profile': 'qwen4', 'kind': 'pc_config', 'model': 'example/model-b', 'models': ['example/model-b'],
                  'setting': 'n_cpu_moe', 'value': 18, 'was': 14, 'aim': 'drops', 'name': 'Expert layers on the CPU 14 → 18',
                  'what': 'On the model PC, example/model-b runs with n_cpu_moe 18 instead of 14.',
                  'why': 'the graphics card had 0.2 GB free and 2 requests dropped', 'reasoning': 'Four more expert layers on the CPU free about a gigabyte.',
                  'pattern': {'title': 'The graphics card filled', 'verdict': 'setup', 'setup_part': 'hardware', 'confidence': 0.7,
                              'checks': ['judgement/some_check'], 'evidence': ['4 requests timed out']}}],
    'qwen3.6': [{'id': 'rv-2', 'profile': 'qwen3.6', 'kind': 'settings', 'does': 'heal_tool_calls', 'fix': 'guard-heal-tool-calls',
                 'settings': {}, 'models': [], 'model': 'example/model-a', 'name': 'Heal tool calls on Qwen3.6',
                 'what': 'The model guard turns a tool call written as text into a real one', 'why': 'one answer was a raw tool call',
                 'reasoning': 'The same mistake Qwen4 makes, seen once.',
                 'pattern': {'title': 'Raw tool-call text', 'verdict': 'setup', 'setup_part': 'template', 'confidence': 0.8,
                             'checks': ['brain/x'], 'evidence': ['an answer started with <tool_call>']}}]}
# Stage 2: how the fixes in use do in real use (counts only), and a proof's verdict; Qwen3.6's loop watch is doubtful.
MF_USE = {
    ('qwen3.6', 'guard-presence-penalty'): {'verdict': 'keep', 'uses': 412, 'line': 'Fine in use', 'details': ['Acted on 412 of 412 requests.']},
    ('qwen3.6', 'guard-loop-watch'): {'verdict': 'doubtful', 'uses': 38, 'line': 'Doubtful in use: a cut was mostly followed by another (7 of 9)',
                                      'why': ['a cut was mostly followed by another (7 of 9)'], 'details': ['Acted on 38 of 412 requests.', 'After a cut: 2 good replies, 7 cut again.'],
                                      'suggest': 'Switch it off, or prove it again on a test night.'},
    ('qwen3.6', 'image-tokens'): {'verdict': 'watch', 'uses': 4, 'line': 'Too little use to judge (4 of 30 uses)', 'details': ['Acted on 4 of 412 requests.']},
    ('qwen4', 'guard-sampling-qwen4'): {'verdict': 'watch', 'uses': 0, 'line': 'Too little use to judge (0 of 30 uses)', 'details': []}}
MF_CONFIGS = {'qwen4': [{'id': 'rv-0', 'profile': 'qwen4', 'model': 'example/model-b', 'name': 'Slots 1 → 2', 'setting': 'parallel', 'value': 2,
                          'was': 1, 'state': 'proven', 'applied': True, 'suggest': False, 'why': 'requests waited for the one slot',
                          'what': 'On the model PC, example/model-b runs with parallel 2 instead of 1.', 'at': 1797400800,
                          'proof': {'verdict': 'proven', 'why': 'it helps: 0 requests dropped or timed out with it, 5 without', 'pairs': 2}}]}
MF_PROOF = {('qwen4', 'guard-heal-tool-calls'): {'verdict': 'proven', 'why': '9 points better with it (the margin: 6)', 'at': 1797400800, 'state': 'proven'}}
def model_fixes_improvement(on):
    v = MF['v']
    v['improvement'] = dict(MF_REVIEW) if on else {'on': False}
    for prof in v['profiles']:
        prof['proposed'] = [dict(x) for x in MF_PROPOSED.get(prof['id'], []) + MF_PROPOSED.get(prof['id'] + '-pc', [])] if on else []
        prof['configs'] = [dict(x) for x in MF_CONFIGS.get(prof['id'], [])] if on else []
        for f in prof['fixes']:
            f.pop('use', None); f.pop('proof', None)
            if on and (prof['id'], f['id']) in MF_USE: f['use'] = dict(MF_USE[(prof['id'], f['id'])])
            if on and (prof['id'], f['id']) in MF_PROOF: f['proof'] = dict(MF_PROOF[(prof['id'], f['id'])])
            f.pop('can_reprove', None)
            if on: f['can_reprove'] = False; _can_reprove(f)
def reprove_api(p):
    m = re.match(r'^/api/v2/models/profiles/([^/]+)/fixes/([^/]+)/reprove$', p)
    MF['asked'].append({'reprove': f'{m.group(1)}/{m.group(2)}'})
    if MF['fail']: return 500, {'error': 'That did not save just now.'}
    prof = next((x for x in MF['v']['profiles'] if x['id'] == m.group(1)), None)
    fix = next((f for f in (prof or {}).get('fixes', []) if f['id'] == m.group(2)), None)
    if fix is None: return 404, {'error': 'There is no such fix.'}
    if not fix.get('can_reprove'): return 400, {'error': 'It is to be proven on the next test night already.'}
    fix['proof'] = {'verdict': 'due', 'state': 'approved', 'kind': 'reprove'}
    _can_reprove(fix)
    return 200, MF['v']
def proposals_api(p, body):
    if MF['v'] is None: MF['v'] = _model_fixes()
    pid = p.rsplit('/', 1)[-1]
    MF['asked'].append({'proposal': pid, 'decide': body.get('decide')})
    if MF['fail']: return 500, {'error': 'Approved, but the guard did not get it: it takes it at the next deploy.'}
    for prof in MF['v']['profiles']:
        q = next((x for x in prof.get('proposed') or [] if x['id'] == pid), None)
        if not q: continue
        prof['proposed'] = [x for x in prof['proposed'] if x['id'] != pid]
        if body.get('decide') == 'approve':
            fix = next((f for f in prof['fixes'] if f['id'] == q.get('fix')), None)
            if fix: fix.update(on=True, default_on=True, proposal=pid)
        return 200, MF['v']
    return 404, {'error': 'There is no such proposal.'}
# Models › Manage › Model improvement: off at first; /__model_improvement resets it (set: fields), GET lists what was saved.
MI = {'v': None, 'asked': []}
def _mi(): return {'on': False, 'backend': 'claude-code', 'api_model': 'anthropic/claude-sonnet-5-5', 'api_monthly_usd': 3.0,
                   'api_key': False, 'api_spent_usd': 0.0, 'reviewer_seen': None, 'last_review': None}
def improvement_api(method, body):
    if MI['v'] is None: MI['v'] = _mi()
    if method == 'GET': return 200, MI['v']
    MI['asked'].append(body)
    if 'backend' in body and body['backend'] not in ('claude-code', 'api'): return 400, {'error': 'The reviewer is Claude Code or a paid model.'}
    if 'api_model' in body and '/' not in str(body['api_model']): return 400, {'error': 'A paid model is written provider/model, e.g. anthropic/claude-sonnet-5-5.'}
    if 'api_key' in body:
        if len(str(body['api_key'])) < 8: return 400, {'error': 'That does not look like a key.'}
        MI['v']['api_key'] = True
    MI['v'].update({k: body[k] for k in ('on', 'backend', 'api_model', 'api_monthly_usd') if k in body})
    return 200, MI['v']
def testing_ground_api(method, p, body):
    if TG['v'] is None: TG['v'] = _testing_ground()
    v = TG['v']
    if method == 'GET': return 200, v
    if method == 'PUT':
        TG['asked'].append(['put', body])
        if body.get('on') and not body.get('candidates'): return 400, {'error': 'Pick a candidate to test, or leave it off.'}
        if not body.get('nights'): return 400, {'error': 'Pick at least one night of the week.'}
        v['settings'] = {k: body.get(k, v['settings'][k]) for k in v['settings']}
        v['next'] = '2026-12-14T01:00' if v['settings']['on'] else None
        return 200, v
    if p.endswith('/tonight'):
        TG['asked'].append(['tonight', body])
        if body.get('on') and not v['settings']['candidates']: return 400, {'error': 'Pick a candidate to test first.'}
        v['tonight'] = bool(body.get('on')); return 200, v
    if p.endswith('/now'):                   # "Test now" (11 Dec): started at once; alone: the agents wait until it ends
        TG['asked'].append(['now', body])
        if v.get('running'): return 409, {'error': 'A test is running already.'}
        if not v['settings']['candidates']: return 409, {'error': 'Pick a candidate to test first.'}
        import time as _t
        hours = body.get('hours') or 3
        v.update(running=True, stopping=False, alone_until=_t.time() + hours * 3600 if body.get('alone') else None,
                 live={'model': 'example/model-a', 'phase': 'running', 'suite': 'writes', 'run': 1, 'runs': 6, 'seconds': 240, 'run_seconds': 240, 'signs': {}})
        return 200, v
    if p.endswith('/stop'):
        TG['asked'].append(['stop'])
        v.update(running=False, stopping=False, alone_until=None, live=None); return 200, v
    action = p.rsplit('/', 1)[-1]
    TG['asked'].append([action])
    if not v.get('proposal') or v['proposal'].get('state') != 'open': return 409, {'error': 'There is nothing waiting for an answer.'}
    if action == 'approve':
        v['proposal'] = {**v['proposal'], 'state': 'approved', 'agents': {'gary': 'switched', 'bela': 'waiting until idle'}}
        v['settings'] = {**v['settings'], 'on': False, 'candidates': []}
        v['switched'] = {'from': 'example/model-a', 'to': 'example/model-b'}; v['current'] = 'example/model-b'
    else:
        v['proposal'] = None
    return 200, v
def model_pc_api(method, p, body):
    if MODEL_PC['v'] is None: MODEL_PC['v'] = _model_pc()
    v = _pc_derive(MODEL_PC['v'])
    if method == 'GET':
        if v.get('seen_at'): v['seen_at'] = _time.time() - 6
        return 200, v
    if method == 'PUT':
        models = body.get('models')
        if not isinstance(models, list) or any(not str(m.get('model') or '').lower().endswith('.gguf') for m in models):
            return 400, {'error': 'model: a path to a .gguf file, without quotes or special characters'}
        v.update(models=models, applied=False); MODEL_PC['asked'].append(['put', [m['id'] for m in models]])
        return 200, v
    action = p.rsplit('/', 1)[-1]
    MODEL_PC['asked'].append([action] + ([body.get('id')] if body.get('id') else []))
    if action == 'find':
        MODEL_PC['asked'][-1] = ['find', body.get('repo'), body.get('file')]; return 200, {**v, 'asked': 'hf/tiny-4b-q4_k_m'}
    if action == 'download':
        name = next((c['name'] for c in v['catalogue'] if c['id'] == body.get('id')), 'Model C')
        v['downloads'] = [{'id': body.get('id'), 'name': name, 'got': 12 * 2**30, 'size': 37 * 2**30, 'state': 'downloading'}]; return 200, v
    if action == 'cancel-download': v['downloads'] = []; return 200, v
    if action == 'notify': MODEL_PC['asked'][-1] = ['notify', body.get('on')]; v['notify'] = bool(body.get('on')); return 200, v
    if action in ('add-game', 'remove-game'):
        MODEL_PC['asked'][-1] = [action, body.get('list'), body.get('name')]
        lst, name = body.get('list') or 'games', str(body.get('name') or '')
        if action == 'add-game':
            if any(n.lower() == name.lower() for n in v[lst]): return 400, {'error': f'{name} is on the list already.'}
            v[lst] = v[lst] + [name]
        else: v[lst] = [n for n in v[lst] if n.lower() != name.lower()]
        return 200, v
    if action == 'look':          # the PC answers at once here: Look now reads again until it has
        v['look'] += 1; v.update(running_now=v['running_now'] + ['ExamplePainter'], running_now_at=_time.time()); return 200, v
    if action == 'restart': v['applied'] = False; return 200, v
    if action == 'link':
        v.update(linked=True, first_wanted=body.get('first') is True); tok = 'made-up-token-for-the-check'
        MODEL_PC['asked'][-1] = ['link', body.get('os'), body.get('first')]; _pc_derive(v)
        if body.get('os') == 'linux':        # as gateway/model_pc.py setup_line: a line for a terminal
            v.update(os='linux')
            return 200, {**v, 'token': tok, 'line': "curl -fsSL '%s/api/v2/model-pc/linux-setup.sh' | bash -s -- --url '%s' --token '%s'" % (body.get('url'), body.get('url'), tok)}
        v.update(os='windows')
        return 200, {**v, 'token': tok, 'line': "& ([scriptblock]::Create((irm '%s/api/v2/model-pc/setup.ps1'))) -Url '%s' -Token '%s'" % (body.get('url'), body.get('url'), tok)}
    return 404, {}

# The Models page's week (9 Dec, gateway/model_stats.py): a week of a household's requests; the PC off for a game mid-day.
FAKE['/api/v2/models/stats'] = json.loads(r'''{"days":7,"since":1796169500,"requests":224,"answered":212,"first":{"n":160,"median":2.4,"p95":38.0,"worst":96.0},"first_with_wait":{"n":160,"median":3.1,"p95":71.0,"worst":212.0},"reply":{"n":160,"median":11.5,"p95":140.0,"worst":612.0},"failures":{"model_off":5,"dropped":3,"loop_cut":1,"error":0,"cut":2,"stopped":1,"total":11,"tools":9},"who":[{"who":"person","requests":140,"busy_s":5400.0,"prompt":4100000,"completion":120000},{"who":"speaker","requests":22,"busy_s":310.0,"prompt":260000,"completion":4000},{"who":"scheduled","requests":44,"busy_s":3900.0,"prompt":2900000,"completion":61000},{"who":"sub","requests":6,"busy_s":420.0,"prompt":180000,"completion":9000}],"agents":[{"agent":"gary","requests":120,"busy_s":6100.0,"prompt":4800000,"completion":130000},{"agent":"household","requests":70,"busy_s":2900.0,"prompt":2100000,"completion":50000},{"agent":"bela","requests":22,"busy_s":1030.0,"prompt":540000,"completion":14000}],"context":[{"agent":"bela","window":118784,"last":21000,"largest":64000,"median":18000,"near":0,"requests":22},{"agent":"gary","window":118784,"last":88000,"largest":112500,"median":41000,"near":7,"requests":114},{"agent":"household","window":118784,"last":26000,"largest":58000,"median":24500,"near":0,"requests":70}],"hours":[{"hour":0,"requests":0,"wait":0,"worst":0},{"hour":1,"requests":0,"wait":0,"worst":0},{"hour":2,"requests":2,"wait":0,"worst":0},{"hour":3,"requests":6,"wait":2.5,"worst":31},{"hour":4,"requests":0,"wait":0,"worst":0},{"hour":5,"requests":0,"wait":0,"worst":0},{"hour":6,"requests":1,"wait":0,"worst":0},{"hour":7,"requests":9,"wait":1.2,"worst":9},{"hour":8,"requests":14,"wait":4.5,"worst":44},{"hour":9,"requests":11,"wait":3.1,"worst":30},{"hour":10,"requests":8,"wait":0.8,"worst":6},{"hour":11,"requests":12,"wait":2.2,"worst":18},{"hour":12,"requests":18,"wait":9.4,"worst":95},{"hour":13,"requests":15,"wait":6.0,"worst":61},{"hour":14,"requests":9,"wait":1.1,"worst":12},{"hour":15,"requests":7,"wait":0.4,"worst":4},{"hour":16,"requests":10,"wait":2.0,"worst":22},{"hour":17,"requests":16,"wait":7.7,"worst":88},{"hour":18,"requests":22,"wait":14.2,"worst":140},{"hour":19,"requests":25,"wait":21.5,"worst":212},{"hour":20,"requests":19,"wait":11.0,"worst":120},{"hour":21,"requests":12,"wait":3.3,"worst":35},{"hour":22,"requests":6,"wait":0.6,"worst":5},{"hour":23,"requests":2,"wait":0,"worst":0}],"daily":[{"day":"2026-12-03","requests":32,"wait":4.1,"p95":47,"waited":6},{"day":"2026-12-04","requests":36,"wait":4.8,"p95":56,"waited":7},{"day":"2026-12-05","requests":40,"wait":5.5,"p95":65,"waited":8},{"day":"2026-12-06","requests":44,"wait":6.2,"p95":74,"waited":9},{"day":"2026-12-07","requests":48,"wait":6.9,"p95":83,"waited":10},{"day":"2026-12-08","requests":52,"wait":7.6,"p95":92,"waited":11},{"day":"2026-12-09","requests":56,"wait":8.3,"p95":101,"waited":12}],"tools":{"steps":310,"answers":160,"per_answer":1.9,"used":298,"failed":9,"known":true,"top":[{"tool":"mcp__logos_calendar__list_events","used":61,"failed":0},{"tool":"terminal","used":54,"failed":5},{"tool":"mcp__logos_web__weather","used":40,"failed":0},{"tool":"read_file","used":38,"failed":1},{"tool":"mcp__logos_house__turn_on","used":33,"failed":2},{"tool":"web_search","used":29,"failed":1},{"tool":"mcp__logos_lists__add_item","used":22,"failed":0}]},"availability":{"watched_s":590000,"lost_s":40200,"up":93.2,"game_s":31800,"off_s":8400},"loads":{"n":9,"median_s":45,"total_s":520,"last":[{"t":1796770400,"m":"model-a","s":45}]},"gpu":[[1796688000,14.6,16.0,58,90,30],[1796688300,14.63,16.0,58,104,30],[1796688600,14.67,16.0,59,117,30],[1796688900,14.7,16.0,59,130,30],[1796689200,14.73,16.0,60,143,30],[1796689500,14.76,16.0,60,156,30],[1796689800,14.79,16.0,61,168,30],[1796690100,14.81,16.0,61,179,30],[1796690400,14.83,16.0,62,190,30],[1796690700,14.85,16.0,62,199,30],[1796691000,14.87,16.0,62,208,30],[1796691300,14.88,16.0,63,216,30],[1796691600,14.89,16.0,63,223,30],[1796691900,14.9,16.0,64,229,30],[1796692200,14.9,16.0,64,233,30],[1796692500,14.9,16.0,64,237,30],[1796692800,14.89,16.0,64,239,30],[1796693100,14.88,16.0,65,240,30],[1796693400,14.87,16.0,65,240,30],[1796693700,14.86,16.0,65,238,30],[1796694000,14.84,16.0,65,235,30],[1796694300,14.82,16.0,66,231,30],[1796694600,14.79,16.0,66,226,30],[1796694900,14.77,16.0,66,220,30],[1796695200,14.74,16.0,66,213,30],[1796695500,14.71,16.0,66,205,30],[1796695800,14.68,16.0,66,195,30],[1796696100,14.64,16.0,66,185,30],[1796696400,14.61,16.0,66,174,30],[1796696700,14.58,16.0,66,163,30],[1796697000,14.54,16.0,66,150,30],[1796697300,14.51,16.0,66,138,30],[1796697600,14.48,16.0,66,125,30],[1796697900,14.45,16.0,65,111,30],[1796698200,14.42,16.0,65,98,30],[1796698500,14.4,16.0,65,96,30],[1796698800,14.37,16.0,65,110,30],[1796699100,14.35,16.0,65,123,30],[1796699400,14.34,16.0,64,136,30],[1796699700,14.32,16.0,64,149,30],[1796700000,14.31,16.0,64,161,30],[1796700300,14.3,16.0,63,173,30],[1796700600,14.3,16.0,63,184,30],[1796700900,14.3,16.0,63,194,30],[1796701200,14.3,16.0,62,204,30],[1796701500,14.31,16.0,62,212,30],[1796701800,14.32,16.0,61,219,30],[1796702100,14.34,16.0,61,226,30],[1796702400,14.36,16.0,61,231,30],[1796702700,14.38,16.0,60,235,30],[1796703000,14.4,16.0,60,238,30],[1796703300,14.43,16.0,59,240,30],[1796703600,14.45,16.0,59,240,30],[1796703900,14.48,16.0,58,239,30],[1796704200,14.52,16.0,58,237,30],[1796704500,14.55,16.0,59,234,30],[1796704800,14.58,16.0,59,229,30],[1796705100,14.62,16.0,60,224,30],[1796705400,14.65,16.0,60,217,30],[1796705700,14.68,16.0,61,209,30],[1796706000,14.71,16.0,61,201,30],[1796706300,14.74,16.0,61,191,30],[1796706600,14.77,16.0,62,180,30],[1796706900,14.8,16.0,62,169,30],[1796707200,14.82,16.0,63,157,30],[1796707500,14.84,16.0,63,145,30],[1796707800,14.86,16.0,63,132,30],[1796708100,14.88,16.0,64,119,30],[1796708400,14.89,16.0,64,105,30],[1796708700,14.89,16.0,64,92,30],[1796709000,14.9,16.0,65,102,30],[1796709300,14.9,16.0,65,116,30],[1796709600,14.9,16.0,65,129,30],[1796709900,14.89,16.0,65,142,30],[1796710200,14.88,16.0,65,154,30],[1796710500,14.87,16.0,66,166,30],[1796710800,14.85,16.0,66,178,30],[1796711100,14.83,16.0,66,189,30],[1796711400,14.81,16.0,66,198,30],[1796711700,14.78,16.0,66,207,30],[1796712000,14.75,16.0,66,215,30],[1796712300,14.72,16.0,66,222,30],[1796712600,14.69,16.0,66,228,30],[1796712900,14.66,16.0,66,233,30],[1796713200,14.63,16.0,66,236,30],[1796713500,14.59,16.0,66,239,30],[1796713800,14.56,16.0,66,240,30],[1796714100,14.53,16.0,65,240,30],[1796714400,14.5,16.0,65,238,30],[1796714700,14.47,16.0,65,236,30],[1796715000,14.44,16.0,65,232,30],[1796715300,14.41,16.0,64,227,30],[1796715600,14.39,16.0,64,221,30],[1796715900,14.36,16.0,64,214,30],[1796716200,14.34,16.0,63,206,30],[1796716500,14.33,16.0,63,196,30],[1796716800,14.32,16.0,63,186,30],[1796717100,14.31,16.0,62,176,30],[1796717400,14.3,16.0,62,164,30],[1796717700,14.3,16.0,62,152,30],[1796718000,14.3,16.0,61,139,30],[1796718300,14.31,16.0,61,126,30],[1796718600,14.32,16.0,60,113,30],[1796718900,14.33,16.0,60,99,30],[1796719200,14.35,16.0,59,94,30],[1796719500,14.37,16.0,59,108,30],[1796719800,14.39,16.0,58,122,30],[1796720100,14.41,16.0,58,135,30],[1796720400,14.44,16.0,59,148,30],[1796720700,14.47,16.0,59,160,30],[1796721000,14.5,16.0,59,172,30],[1796721300,14.53,16.0,60,183,30],[1796721600,14.56,16.0,60,193,30],[1796721900,14.6,16.0,61,202,30],[1796722200,14.63,16.0,61,211,30],[1796722500,14.66,16.0,62,219,30],[1796722800,14.7,16.0,62,225,30],[1796723100,14.73,16.0,63,230,30],[1796723400,14.76,16.0,63,235,30],[1796723700,14.78,16.0,63,238,30],[1796724000,14.81,16.0,64,239,30],[1796724300,1.2,16.0,41,22,30],[1796724600,1.2,16.0,41,22,30],[1796724900,1.2,16.0,41,22,30],[1796725200,1.2,16.0,41,22,30],[1796725500,1.2,16.0,41,22,30],[1796725800,1.2,16.0,41,22,30],[1796726100,1.2,16.0,41,22,30],[1796726400,1.2,16.0,41,22,30],[1796726700,1.2,16.0,41,22,30],[1796727000,1.2,16.0,41,22,30],[1796727300,1.2,16.0,41,22,30],[1796727600,1.2,16.0,41,22,30],[1796727900,1.2,16.0,41,22,30],[1796728200,1.2,16.0,41,22,30],[1796728500,1.2,16.0,41,22,30],[1796728800,1.2,16.0,41,22,30],[1796729100,1.2,16.0,41,22,30],[1796729400,1.2,16.0,41,22,30],[1796729700,1.2,16.0,41,22,30],[1796730000,1.2,16.0,41,22,30],[1796730300,1.2,16.0,41,22,30],[1796730600,1.2,16.0,41,22,30],[1796730900,1.2,16.0,41,22,30],[1796731200,1.2,16.0,41,22,30],[1796731500,1.2,16.0,41,22,30],[1796731800,1.2,16.0,41,22,30],[1796732100,1.2,16.0,41,22,30],[1796732400,1.2,16.0,41,22,30],[1796732700,1.2,16.0,41,22,30],[1796739000,14.61,16.0,62,128,30],[1796739300,14.64,16.0,63,114,30],[1796739600,14.68,16.0,63,101,30],[1796739900,14.71,16.0,63,93,30],[1796740200,14.74,16.0,64,106,30],[1796740500,14.77,16.0,64,120,30],[1796740800,14.79,16.0,64,133,30],[1796741100,14.82,16.0,65,146,30],[1796741400,14.84,16.0,65,158,30],[1796741700,14.86,16.0,65,170,30],[1796742000,14.87,16.0,65,181,30],[1796742300,14.89,16.0,66,192,30],[1796742600,14.89,16.0,66,201,30],[1796742900,14.9,16.0,66,210,30],[1796743200,14.9,16.0,66,218,30],[1796743500,14.9,16.0,66,224,30],[1796743800,14.89,16.0,66,230,30],[1796744100,14.88,16.0,66,234,30],[1796744400,14.87,16.0,66,237,30],[1796744700,14.85,16.0,66,239,30],[1796745000,14.83,16.0,66,240,30],[1796745300,14.81,16.0,66,239,30],[1796745600,14.78,16.0,66,238,30],[1796745900,14.76,16.0,65,235,30],[1796746200,14.73,16.0,65,231,30],[1796746500,14.7,16.0,65,225,30],[1796746800,14.66,16.0,65,219,30],[1796747100,14.63,16.0,65,211,30],[1796747400,14.6,16.0,64,203,30],[1796747700,14.56,16.0,64,193,30],[1796748000,14.53,16.0,64,183,30],[1796748300,14.5,16.0,63,172,30],[1796748600,14.47,16.0,63,160,30],[1796748900,14.44,16.0,63,148,30],[1796749200,14.41,16.0,62,135,30],[1796749500,14.39,16.0,62,122,30],[1796749800,14.37,16.0,61,108,30],[1796750100,14.35,16.0,61,95,30],[1796750400,14.33,16.0,61,99,30],[1796750700,14.32,16.0,60,112,30],[1796751000,14.31,16.0,60,126,30],[1796751300,14.3,16.0,59,139,30],[1796751600,14.3,16.0,59,152,30],[1796751900,14.3,16.0,58,164,30],[1796752200,14.31,16.0,58,175,30],[1796752500,14.32,16.0,59,186,30],[1796752800,14.33,16.0,59,196,30],[1796753100,14.34,16.0,60,205,30],[1796753400,14.36,16.0,60,214,30],[1796753700,14.38,16.0,60,221,30],[1796754000,14.41,16.0,61,227,30],[1796754300,14.44,16.0,61,232,30],[1796754600,14.47,16.0,62,236,30],[1796754900,14.5,16.0,62,238,30],[1796755200,14.53,16.0,63,240,30],[1796755500,14.56,16.0,63,240,30],[1796755800,14.59,16.0,63,239,30],[1796756100,14.63,16.0,64,237,30],[1796756400,14.66,16.0,64,233,30],[1796756700,14.69,16.0,64,228,30],[1796757000,14.72,16.0,65,222,30],[1796757300,14.75,16.0,65,215,30],[1796757600,14.78,16.0,65,208,30],[1796757900,14.81,16.0,65,199,30],[1796758200,14.83,16.0,65,189,30],[1796758500,14.85,16.0,66,178,30],[1796758800,14.87,16.0,66,167,30],[1796759100,14.88,16.0,66,155,30],[1796759400,14.89,16.0,66,142,30],[1796759700,14.9,16.0,66,129,30],[1796760000,14.9,16.0,66,116,30],[1796760300,14.9,16.0,66,102,30],[1796760600,14.89,16.0,66,91,30],[1796760900,14.89,16.0,66,105,30],[1796761200,14.88,16.0,66,118,30],[1796761500,14.86,16.0,66,132,30],[1796761800,14.84,16.0,66,145,30],[1796762100,14.82,16.0,65,157,30],[1796762400,14.8,16.0,65,169,30],[1796762700,14.77,16.0,65,180,30],[1796763000,14.74,16.0,65,191,30],[1796763300,14.71,16.0,64,200,30],[1796763600,14.68,16.0,64,209,30],[1796763900,14.65,16.0,64,217,30],[1796764200,14.62,16.0,64,224,30],[1796764500,14.58,16.0,63,229,30],[1796764800,14.55,16.0,63,234,30],[1796765100,14.52,16.0,62,237,30],[1796765400,14.49,16.0,62,239,30],[1796765700,14.46,16.0,62,240,30],[1796766000,14.43,16.0,61,240,30],[1796766300,14.4,16.0,61,238,30],[1796766600,14.38,16.0,60,235,30],[1796766900,14.36,16.0,60,231,30],[1796767200,14.34,16.0,59,226,30],[1796767500,14.32,16.0,59,219,30],[1796767800,14.31,16.0,58,212,30],[1796768100,14.3,16.0,58,204,30],[1796768400,14.3,16.0,58,194,30],[1796768700,14.3,16.0,59,184,30],[1796769000,14.3,16.0,59,173,30],[1796769300,14.31,16.0,60,161,30],[1796769600,14.32,16.0,60,149,30],[1796769900,14.34,16.0,61,136,30],[1796770200,14.35,16.0,61,123,30],[1796770500,14.37,16.0,62,110,30],[1796770800,14.4,16.0,62,96,30],[1796771100,14.42,16.0,62,97,30],[1796771400,14.45,16.0,63,111,30],[1796771700,14.48,16.0,63,124,30],[1796772000,14.51,16.0,64,137,30],[1796772300,14.54,16.0,64,150,30],[1796772600,14.58,16.0,64,162,30],[1796772900,14.61,16.0,64,174,30],[1796773200,14.64,16.0,65,185,30],[1796773500,14.67,16.0,65,195,30],[1796773800,14.71,16.0,65,204,30],[1796774100,14.74,16.0,65,213,30]]}''')
# 11 Dec: the fixed prompt (gateway/model_stats.py prompt): worked out with the real rule, so the fixture cannot drift from it.
PROMPT_NEED = FIT.window_need(50240)
def _prompt_agent(agent, fixed, parts, context, short=None, estimated=False, talk=None, rng=None, groups=(), largest=()):
    need = FIT.window_need(fixed)
    return {'agent': agent, 'kind': 'person', 'fixed': fixed, 'at': 1796770400, 'clean': not estimated, 'estimated': estimated, 'parts': parts,
            'tools': {'count': 74, 'groups': [{'group': g, 'tokens': t} for g, t in groups], 'largest': [{'tool': n, 'tokens': t} for n, t in largest]},
            'talk': talk, 'fixed_range': rng, 'short': short, 'context': context, 'room': FIT.room_before_summary(context, fixed),
            'mark': FIT.window_mark(context, need, 'context')}
FAKE['/api/v2/models/stats']['prompt'] = {'agents': [
    _prompt_agent('gary', 50240, {'tools': 30640, 'rules': 14200, 'skills': 2600, 'memory': 1900, 'persona': 600, 'other': 300}, 81920,
                  talk={'median': 2100, 'p90': 9800, 'largest': 22000}, rng={'least': 49800, 'most': 51200},
                  groups=(('built_in', 12000), ('mail', 6100)), largest=(('mcp_mail_send', 900), ('terminal', 820))),
    _prompt_agent('household', 24800, {'tools': 14000, 'rules': 8000, 'skills': 1500, 'memory': 900, 'persona': 300, 'other': 100}, 118784, short=7480,
                  talk={'median': 1500, 'p90': 4000, 'largest': 9000}, rng={'least': 24500, 'most': 24900}, groups=(('built_in', 9000),), largest=(('terminal', 820),)),
    _prompt_agent('bela', 46000, {'tools': 28000, 'rules': 12000, 'skills': 2000, 'memory': 3500, 'persona': 400, 'other': 100}, 118784, estimated=True)],
  'need': {**PROMPT_NEED, 'agent': 'gary'}}
# What each agent keeps (gateway/memory_layers.py): the built-in memory in characters, and the brain's pages.
FAKE['/api/v2/models/stats']['keeps'] = [
    {'agent': 'gary', 'limit': 12000, 'total': 7400, 'index': 5000, 'own': 2400, 'free': 4600, 'notes': 8, 'pages': 143, 'brain_kb': 900},
    {'agent': 'household', 'limit': 12000, 'total': 11700, 'index': 400, 'own': 11300, 'free': 300, 'notes': 1, 'pages': 1}]
FAKE['/api/v2/models/local-cost'] = json.loads(r'''{"as_of":"2026-11-28T12:00:00+00:00","since":"2026-11-10T09:00:00+00:00","month":"November 2026","today":{"tokens":{"prompt":4600000,"cached":3450000,"completion":159000},"requests":150,"busy_s":3900.0,"long_requests":2,"energy":{"answering_kwh":0.81,"loaded_kwh":1.58,"answering_s":10800,"loaded_s":50400},"local":{"answering":0.2025,"loaded":0.395,"total":0.5975},"cloud":[{"model":"haiku-5.5","label":"Claude Haiku 5.5","usd":0.2695,"cost":0.212905,"saved":-0.384595},{"model":"sonnet-5.5","label":"Claude Sonnet 5.5","usd":4.235,"cost":3.34565,"saved":2.74815},{"model":"opus-5.5","label":"Claude Opus 5.5","usd":8.47,"cost":6.6913,"saved":6.0938}],"by_who":{"person":{"requests":120,"prompt":4000000,"cached":3000000,"completion":150000,"busy_s":3600.0},"speaker":{"requests":30,"prompt":600000,"cached":450000,"completion":9000,"busy_s":300.0}},"cache_measured":true,"days_without_cache":0,"energy_measured":true},"this_month":{"tokens":{"prompt":87400000,"cached":65550000,"completion":3021000},"requests":2850,"busy_s":74100.0,"long_requests":38,"energy":{"answering_kwh":15.39,"loaded_kwh":30.02,"answering_s":205200,"loaded_s":957600},"local":{"answering":3.8475,"loaded":7.505,"total":11.3525},"cloud":[{"model":"haiku-5.5","label":"Claude Haiku 5.5","usd":5.1205,"cost":4.045195,"saved":-7.307305},{"model":"sonnet-5.5","label":"Claude Sonnet 5.5","usd":80.465,"cost":63.56735,"saved":52.21485},{"model":"opus-5.5","label":"Claude Opus 5.5","usd":160.93,"cost":127.1347,"saved":115.7822}],"by_who":{"person":{"requests":2280,"prompt":76000000,"cached":57000000,"completion":2850000,"busy_s":68400.0},"speaker":{"requests":570,"prompt":11400000,"cached":8550000,"completion":171000,"busy_s":5700.0}},"cache_measured":true,"days_without_cache":0,"energy_measured":true},"all":{"tokens":{"prompt":87400000,"cached":65550000,"completion":3021000},"requests":2850,"busy_s":74100.0,"long_requests":38,"energy":{"answering_kwh":15.39,"loaded_kwh":30.02,"answering_s":205200,"loaded_s":957600},"local":{"answering":3.8475,"loaded":7.505,"total":11.3525},"cloud":[{"model":"haiku-5.5","label":"Claude Haiku 5.5","usd":5.1205,"cost":4.045195,"saved":-7.307305},{"model":"sonnet-5.5","label":"Claude Sonnet 5.5","usd":80.465,"cost":63.56735,"saved":52.21485},{"model":"opus-5.5","label":"Claude Opus 5.5","usd":160.93,"cost":127.1347,"saved":115.7822}],"by_who":{"person":{"requests":2280,"prompt":76000000,"cached":57000000,"completion":2850000,"busy_s":68400.0},"speaker":{"requests":570,"prompt":11400000,"cached":8550000,"completion":171000,"busy_s":5700.0}},"cache_measured":true,"days_without_cache":0,"energy_measured":true},"projected":{"local":12.9612,"cloud":[{"model":"haiku-5.5","label":"Claude Haiku 5.5","cost":4.6184,"saved":-8.3428},{"model":"sonnet-5.5","label":"Claude Sonnet 5.5","cost":72.5749,"saved":59.6137},{"model":"opus-5.5","label":"Claude Opus 5.5","cost":145.1497,"saved":132.1886}],"from_days":6.5},"settings":{"price_per_kwh":0.25,"currency":"GBP","usd_rate":0.79,"baseline_watts":null,"baseline_used":30,"baseline_from":"measured","idle_measured_watts":30},"prices":{"as_of":"2026-11","models":[{"model":"haiku-5.5","label":"Claude Haiku 5.5","input":0.1,"output":0.5,"cache_read":0.01,"assumed":["cache_read"],"long":{"over":100000,"input":0.5,"output":2.5,"cache_read":0.05}},{"model":"sonnet-5.5","label":"Claude Sonnet 5.5","input":2.0,"output":10.0,"cache_read":0.1,"assumed":[]},{"model":"opus-5.5","label":"Claude Opus 5.5","input":4.0,"output":20.0,"cache_read":0.2,"assumed":[]}]}}''')
# Settings › House speaker: the real list of voices (gateway/tts.py is stdlib only), and a silent three-second sample.
import importlib.util, io, wave
_spec = importlib.util.spec_from_file_location('tts', os.path.join(REPO, 'gateway/tts.py')); TTS = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(TTS)
# 13 Dec: /api/v2/models/series (gateway/model_series.py), the Models dashboard's time series: a household's day made the same
# way every time, then run through the real builder. Busy 07-09 and 18-22, a game yesterday afternoon, the model off from
# 20:30 yesterday to 01:03, a load right after, a test night 02:00-06:00 and a deploy at 06:40. "Now" is 10:15 today.
# ?range=1h|24h|7d|30d, &as=user for a person who is not an admin (sees only Gary's agent by name, no cost, deploys or tests).
def _series_source():
    import random, datetime as dt
    rnd = random.Random(1213)
    today = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    def at(days_ago, h, m=0): return (today - dt.timedelta(days=days_ago)).replace(hour=h, minute=m).timestamp()
    now, begin = at(0, 10, 15), at(31, 0)
    out_of = [(at(1, 15), at(1, 16, 30), 'game'), (at(4, 19), at(4, 20), 'game'), (at(1, 20, 30), at(0, 1, 3), 'off'), (at(0, 1, 3), at(0, 1, 4), 'loading')]
    out_of.sort()
    spans, t = [], begin
    for t0, t1, why in out_of:
        if t0 > t: spans.append([t, t0, 'ready'])
        spans.append([t0, t1, why]); t = t1
    spans.append([t, now, 'ready'])
    def down(x): return any(a <= x < b and why in ('off', 'game') for a, b, why in out_of)
    night = (at(0, 2), at(0, 6))
    weight = {7: 6, 8: 8, 9: 5, 12: 3, 13: 2, 14: 1, 15: 1, 16: 2, 17: 3, 18: 7, 19: 9, 20: 9, 21: 7, 22: 4, 3: 1}
    rows, tok = [], {}
    for d in range(31, -1, -1):
        for h in range(24):
            t0 = at(d, h)
            if t0 >= now: break
            rate = weight.get(h, 1 if 6 <= h <= 23 else 0) * (1.0 if d < 8 else 0.7)
            for _ in range(int(rate + rnd.random())):
                t = t0 + rnd.uniform(0, 3600)
                if t >= now or down(t) or night[0] <= t < night[1]: continue
                w = rnd.choices(['person', 'speaker', 'scheduled', 'sub'], [55, 15, 25, 5])[0]
                a = {'person': rnd.choice(['gary', 'gary', 'bela', 'household']), 'speaker': 'household', 'scheduled': rnd.choice(['gary', 'bela', 'household']), 'sub': 'gary'}[w]
                r = {'t': round(t, 1), 'w': w, 'a': a}
                roll = rnd.random()
                if roll < 0.03: r['st'] = rnd.choice(['dropped', 'model_busy', 'error'])
                else:
                    c = int(rnd.uniform(40, 700)); f = round(1.0 + rnd.expovariate(1 / 1.6), 1)
                    p = rnd.randint(9000, 60000) if a != 'gary' or rnd.random() < 0.8 else rnd.randint(95000, 112000)
                    r.update(f=f, q=round(rnd.expovariate(1 / (rate * 0.8)) if rate > 6 and rnd.random() < 0.5 else 0, 1),
                             s=round(f + c / rnd.uniform(14, 22), 1), c=c, p=p)
                    if rnd.random() < 0.4: r['k'] = 1
                    if roll > 0.99: r['x'] = 1
                    if d < 8 and rnd.random() < 0.5:
                        r['tb'] = rnd.sample(['terminal', 'read_file', 'web_search', 'mcp__logos_calendar__list_events', 'mcp__logos_house__turn_on'], 2)
                        if rnd.random() < 0.1: r['tf'] = r['tb'][:1]
                    slot = int(t // 300) * 300
                    cell = tok.setdefault(slot, [0, 0, 0]); cell[0] += int(p * 0.25); cell[1] += int(p * 0.75); cell[2] += c
                rows.append(r)
    rows.sort(key=lambda r: r['t'])
    gpu, gpu_h, hours = [], {}, {}
    for slot in range(int(begin // 300) * 300, int(now // 300) * 300, 300):
        busy = min(1.0, weight.get(dt.datetime.fromtimestamp(slot).hour, 1) / 9)
        if down(slot): pt = [slot, 1.2, 16.0, 41, 22, 0, 20]
        else: pt = [slot, round(14.3 + 0.5 * busy + 0.02 * rnd.random(), 2), 16.0, int(56 + 10 * busy), int(90 + 150 * busy), int(15 + 60 * busy), 20]
        hours.setdefault(slot // 3600 * 3600, []).append(pt)
        if slot >= now - 8 * 86400: gpu.append(pt)
    for hr, pts in sorted(hours.items()):
        if hr < now - 8 * 86400:
            n = len(pts); gpu_h[hr] = [hr, round(sum(p[1] for p in pts) / n, 2), max(p[1] for p in pts), max(p[3] for p in pts), round(sum(p[4] for p in pts) / n), round(sum(p[5] for p in pts) / n), n * 20]
    gpu_m = [[m, pt[1], 16.0, pt[3], pt[4], pt[5], 4] for m in range(int((now - 3 * 3600) // 60) * 60, int(now // 60) * 60, 60)
             for pt in [next(p for p in reversed(gpu) if p[0] <= m)]]
    tok_5, tok_h = [], {}
    for slot, v in sorted(tok.items()):
        if slot >= now - 8 * 86400: tok_5.append([slot, *v])
        else:
            cell = tok_h.setdefault(slot // 3600 * 3600, [slot // 3600 * 3600, 0, 0, 0])
            for i in (0, 1, 2): cell[i + 1] += v[i]
    data = {'rows': rows, 'off': {}, 'seen': {}, 'spans': spans, 'gpu': gpu, 'gpu_h': sorted(gpu_h.values()), 'gpu_m': gpu_m, 'tok': tok_5,
            'tok_h': sorted(tok_h.values()), 'loads': [{'t': int(at(0, 1, 3)), 'm': 'model-a', 's': 58}, {'t': int(at(3, 3, 10)), 'm': 'model-a', 's': 61}]}
    deploys = [{'state': 'done', 'finished': dt.datetime.utcfromtimestamp(at(0, 6, 40)).strftime('%Y-%m-%dT%H:%M:%SZ'), 'after': 'abc1234'}]
    tests = [{'started_at': night[0], 'ended': dt.datetime.fromtimestamp(night[1]).isoformat(timespec='minutes'), 'outcome': 'ran',
              'verdict': {'summary': 'Model B no faster than model A'}}]
    return data, now, deploys, tests
_SERIES_SRC = []
def series_fake(query):
    from gateway import model_series
    if not _SERIES_SRC: _SERIES_SRC.append(_series_source())
    data, now, deploys, tests = _SERIES_SRC[0]
    q = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
    rng, admin = q.get('range', '24h'), q.get('as') != 'user'
    cost = None
    if admin:
        lc = FAKE['/api/v2/models/local-cost']
        cost = (lambda dates: lc['today'] if len(dates) <= 1 else lc['this_month'], 'GBP', lambda ts: '2026-12-01')
    return model_series.build(data, rng if rng in model_series.RANGES else '24h', now, only=None if admin else {'gary'},
                              windows={'gary': 118784, 'household': 118784, 'bela': 118784}, admin=admin, cost=cost,
                              deploys=deploys if admin else (), tests=tests if admin else ())
FAKE['/api/v2/models/series'] = series_fake('range=24h')

FAKE['/api/v2/speaker'] = {'on': True, 'problem': '', 'voices': [{'id': i, 'name': n, 'accent': a, 'who': w, 'lang': TTS.language(i)} for i, (n, a, w) in TTS.VOICES.items()],
  'agents': [{'name': 'household', 'display_name': 'Household agent', 'shared': True, 'speaks': True, 'voice': TTS.DEFAULT_VOICE, 'default': TTS.DEFAULT_VOICE,
              'voice_fr': 'fr_FR-tom-medium', 'default_fr': 'fr_FR-tom-medium', 'set_by': None},
             {'name': 'gary', 'display_name': "Gary's agent", 'shared': False, 'speaks': False, 'voice': TTS.DEFAULT_VOICE, 'default': TTS.DEFAULT_VOICE,
              'voice_fr': 'fr_FR-tom-medium', 'default_fr': 'fr_FR-tom-medium', 'set_by': None}],
  'installed': [{'code': 'en', 'name': 'English'}, {'code': 'fr', 'name': 'French'}],
  'more': [{'code': 'de', 'name': 'German'}, {'code': 'es', 'name': 'Spanish'}, {'code': 'it', 'name': 'Italian'}]}
for _a in FAKE['/api/v2/speaker']['agents']: _a.update(languages=['en', 'fr'], last_used=None)
FAKE['/api/v2/speaker']['agents'][0]['last_used'] = int(datetime.datetime.now().timestamp()) - 600
# Settings › Switches and plugs (4 Dec): what gateway/house_switches_api.py gives the admin. Made-up names.
_SWITCHES = [{'id': 'switch.example_plug', 'name': 'Example plug', 'room': 'Living room', 'state': 'off'},
             {'id': 'switch.example_lamp_plug', 'name': 'Lamp plug', 'room': 'Living room', 'state': 'on'},
             {'id': 'switch.example_fan_plug', 'name': 'Desk fan plug', 'room': 'Office', 'state': 'off'},
             {'id': 'switch.example_spare', 'name': 'Spare socket', 'room': '', 'state': 'unavailable'}]
_SWITCHES_TICKED = set()
def switches_state():
    known = {x['id'] for x in _SWITCHES}
    return {'switches': [{**x, 'on': x['state'] == 'on', 'ticked': x['id'] in _SWITCHES_TICKED} for x in _SWITCHES],
            'gone': sorted(_SWITCHES_TICKED - known), 'ticked': len(_SWITCHES_TICKED), 'max': 100, 'ready': True}
def switches_put(body):
    ids = body.get('switches')
    if body.get('reset'):
        _SWITCHES_TICKED.clear(); _SWITCHES_TICKED.update(body.get('ticked') or []); return 200, switches_state()
    known = {x['id'] for x in _SWITCHES} | _SWITCHES_TICKED
    if not isinstance(ids, list) or any(i not in known for i in ids):
        return 400, {'error': 'bad_choice', 'message': 'Only switches and plugs from the list can be chosen.'}
    _SWITCHES_TICKED.clear(); _SWITCHES_TICKED.update(ids)
    return 200, {**switches_state(), 'applied': 'applied'}
# Settings › Speaker › The speaker's button (3 Dec): the household's choices, as gateway/speaker_button.py gives them.
FAKE['/api/v2/speaker/button'] = {'household': 'household', 'press': 'Stops what is playing', 'hold': 'household', 'double': 'nothing',
  'can_change': True, 'options': {
    'hold': [{'value': 'household', 'label': 'Talk to Household agent', 'short': "The household's agent"},
             {'value': 'gary', 'label': "Talk to Gary's agent", 'short': 'Answers only its own people'},
             {'value': 'nothing', 'label': 'Nothing', 'short': 'Holding it does nothing'}],
    'double': [{'value': 'nothing', 'label': 'Nothing', 'short': 'A double press does nothing'},
               {'value': 'stop_timers', 'label': 'Stop all timers', 'short': 'Ringing or not, every timer of the household'},
               {'value': 'quick:lounge cosy', 'label': '“make the lounge cosy”', 'short': 'Quick command: lounge lights on at 40%'}]}}
# Settings › Speaker › Tests (7 Dec, gateway/speaker_tests.py): the real switches, made-up results and clips.
from gateway import speaker_tests as _st
def _speaker_tests_fake():
    rows = []
    for sw in _st.SWITCHES:
        r = {'id': sw.id, 'label': sw.label, 'group': sw.group, 'tip': sw.tip, 'kind': sw.kind, 'default': sw.default}
        if sw.kind in ('switch', 'timed'): r['on'] = sw.default
        if sw.kind == 'timed': r['until'] = 0; r['kept'] = 0 if sw.id == 'record_commands' else 3
        if sw.kind == 'ha': r.update(on=True, known=True)
        rows.append(r)
    res = {i: {'on': {'n': 0, 'first': 0}, 'off': {'n': 0, 'first': 0}} for i in _st.IDS}
    res['wake_at_once'] = {'on': {'n': 31, 'first': 24}, 'off': {'n': 9, 'first': 5}}
    res['turn_guess'] = {'on': {'n': 40, 'first': 29}, 'off': {'n': 0, 'first': 0}}
    res['unclear_sorry'] = {'on': {'n': 12, 'first': 7}, 'off': {'n': 28, 'first': 22}}
    res['gap_free_start'] = {'on': {'n': 40, 'first': 30}, 'off': {'n': 0, 'first': 0}, 'filled': {'n': 14, 's': 0.42}}   # 8 Dec
    res['tv_front_command'] = {'on': {'n': 20, 'first': 15}, 'off': {'n': 0, 'first': 0}, 'used': {'n': 4}}   # 16 Dec
    return {'groups': [{'id': g, 'name': n} for g, n in _st.GROUPS], 'switches': rows,
            'results': {'switches': res, 'requests': 40, 'first': 29, 'days': 7}, 'clips': 3}
SPEAKER_TESTS = _speaker_tests_fake()
FAKE['/api/v2/speaker/tests'] = SPEAKER_TESTS
# 13 Dec: wake word test mode (gateway/wake_test_mode.py) and the kept recordings (gateway/speaker_clips.py). POST
# /__speaker_listen {"mode": off|on|empty|down|unset} sets the scene: off (rows waiting for the switch), on with what it
# heard, on with nothing heard yet, on with the container not answering, or no wake words here.
def _speaker_listen_fake(mode='off'):
    now = datetime.datetime.now().timestamp()
    rows = [{'t': now - 20, 'at': '', 's': 1.4, 'loud': -11.8, 'room': -48.0, 'heard': 'hey juno what time is it',
             'spotter': ['Hey Juno'], 'second': ['Hey Juno'], 'wake': 'Hey Juno', 'wake_by': 'spotter'},
            {'t': now - 75, 'at': '', 's': 0.7, 'loud': -24.0, 'room': -47.0, 'heard': 'you know',
             'spotter': [], 'second': ['Juno'], 'wake': None, 'wake_by': None},
            {'t': now - 140, 'at': '', 's': 2.9, 'loud': -18.5, 'room': -46.0, 'heard': None,
             'spotter': [], 'second': [], 'wake': None, 'wake_by': None}]
    clips = [{'id': 'w-101500-120', 'source': 'wake', 't': now - 3600, 'seconds': 2.0, 'heard': 'juno turn the', 'phrase': None, 'how': 'spotter'},
             {'id': 'w-100200-040', 'source': 'wake', 't': now - 4400, 'seconds': 2.0, 'heard': 'you know', 'phrase': 'Juno', 'how': 'second check turned it down'},
             {'id': 's-095000-300', 'source': 'stt', 't': now - 7000, 'seconds': 3.4, 'heard': None, 'phrase': None, 'how': None}]
    if mode == 'commands':                   # 31 Dec: every command recorded, more than are listed, two days old
        clips = clips[:1] + [{'id': f'r-20261229-1015{i:02d}-120', 'source': 'command', 't': now - 2 * 86400 - i * 60, 'seconds': 6.2,
                              'heard': 'turn off the lounge lights', 'phrase': None, 'how': None} for i in range(23)]
    return {'mode': mode, 'rows': rows, 'clips': clips, 'until': now + 1800 if mode in ('on', 'empty', 'down') else 0}
SPEAKER_LISTEN = _speaker_listen_fake()
def speaker_listen_state(rows=True):
    L = SPEAKER_LISTEN
    on = L['mode'] in ('on', 'empty', 'down') and L['until'] > datetime.datetime.now().timestamp()
    sw = [r for r in SPEAKER_TESTS['switches'] if r['kind'] in ('switch', 'timed')]
    return {'speaker': True, 'set_up': L['mode'] != 'unset', 'on': on, 'until': L['until'] if on else 0, 'minutes': 30,
            'rows': L['rows'] if on and rows and L['mode'] == 'on' else [], 'problem': 'The wake word service did not answer, so what it heard cannot be shown.' if on and L['mode'] == 'down' else '',
            'switches_on': sum(1 for r in sw if r.get('on')), 'switches': len(sw)}
# Settings › Quick commands (3 Dec): the household's commands with their phrases (a misheard one too), what the speaker
# heard and did not understand, made by the real library (gateway/fast_home.py, stdlib only) in a scratch folder, so
# the shapes are the server's. checks/quick_commands_edit.mjs starts from these.
def _quick():
    import tempfile, time as _t
    from gateway import fast_home as _fh
    now = _t.time()
    house = {'lights': [{'id': 'light.desk_office', 'name': 'Desk lamp', 'room': 'Office', 'state': 'off'},
                        {'id': 'light.desk_strip', 'name': 'Desk strip', 'room': 'Office', 'state': 'off'},
                        {'id': 'light.lounge_floor', 'name': 'Lounge floor lamp', 'room': 'Lounge', 'state': 'on', 'brightness': 60},
                        {'id': 'light.lounge_ceiling', 'name': 'Lounge ceiling', 'room': 'Lounge', 'state': 'off'},
                        {'id': 'light.bedside', 'name': 'Bedside', 'room': 'Bedroom', 'state': 'off'},
                        {'id': 'light.kitchen', 'name': 'Kitchen ceiling', 'room': 'Kitchen', 'state': 'off'}],
             'rooms': [{'id': 'area.office', 'name': 'Office', 'lights': ['light.desk_office', 'light.desk_strip']},
                       {'id': 'area.lounge', 'name': 'Lounge', 'lights': ['light.lounge_floor', 'light.lounge_ceiling']},
                       {'id': 'area.bedroom', 'name': 'Bedroom', 'lights': ['light.bedside']},
                       {'id': 'area.kitchen', 'name': 'Kitchen', 'lights': ['light.kitchen']}],
             # 3 Dec: the house's scenes, a command may set one (made-up names).
             'scenes': [{'id': 'scene.lounge_relax', 'name': 'Relax', 'room': 'Lounge'},
                        {'id': 'scene.bedroom_relax', 'name': 'Relax', 'room': 'Bedroom'},
                        {'id': 'scene.kitchen_bright', 'name': 'Bright', 'room': 'Kitchen'}]}
    cat = _fh.Catalogue.build(house)
    _QUICK_CAT.append(cat)
    # 7 Dec: made as before names were heard by their sound ("the disk lights on" would now be the desk lamp's own).
    sounded, _fh._test_on = _fh._test_on, lambda sid: sid != 'names_by_sound' and sounded(sid)
    try:
        return _quick_made(_fh, house, cat, now, tempfile)
    finally:
        _fh._test_on = sounded


def _quick_made(_fh, house, cat, now, tempfile):
    with tempfile.TemporaryDirectory() as d:
        lib = _fh.Library({'HOME': d}, 'household', clock=lambda: now - 3600)
        desk = lib.create(_fh.entry_for(['area.office'], True, 80, cat), ['work mode', 'the disk lights on', 'start work', 'desk time', 'office bright please'], cat)
        lib.create(_fh.entry_for(['area.lounge'], False, None, cat), ['lounge to sleep', 'goodnight lounge'], cat)
        lib.create(_fh.scene_entry('scene.lounge_relax', cat), ['film night', 'movie time'], cat)
        lib.learn('we are out of milk', {'action': 'list_add', 'list': 'Shopping list', 'items': ['Milk'], 'entities': [], 'names': {},
                                         'what': 'milk on the shopping list', 'does': 'milk on the shopping list', 'agent': 'household'})
        lib.learn('reading light please', {**_fh.entry_from_call({'targets': ['Bedside'], 'on': True, 'brightness': 50}, cat), 'agent': 'household'})
        # 7 Dec: a wording learnt when a request was said again (speaker test learn_from_retries), removable on its page.
        lib.learn('turn of the kitchen', {**_fh.entry_from_call({'targets': ['Kitchen'], 'on': False}, cat), 'agent': 'household'}, source=_fh.RETRY)
        for _ in range(4): lib.used(_fh.skeleton('the disk lights on'))
        lib.clock = lambda: now - 1200
        for _ in range(3): lib.heard('turn on the disc lamp')
        lib.clock = lambda: now - 300
        lib.heard('lounch lights off')
        lib.data['blocked']['turn on counter'] = now - 86400
        out = {'household': 'household', 'enabled': True, 'house': True, 'window_s': 120, 'commands': lib.commands(), 'phrases': lib.listing(),
               'heard': lib.heard_list(), 'recent': [{'id': 'a1', 'at': int(now) - 20, 'phrase': 'turn off the kitchen lights', 'does': 'kitchen lights off',
                                                      'who': 'sam', 'agent': 'household', 'undone': False, 'can_undo': True}]}
    targets = [{'id': t.id, 'name': t.name, 'kind': t.kind, 'room': cat.room_of(t.id) if t.kind == 'light' else '', 'lights': len(t.lights)} for t in cat.targets]
    targets.sort(key=lambda t: (t['kind'] != 'room', t['name'].lower()))
    scenes = sorted(house['scenes'], key=lambda x: (x['room'].lower(), x['name'].lower()))
    return out, {'targets': targets, 'scenes': scenes, 'reachable': True}, desk
_QUICK_CAT = []
FAKE['/api/v2/quick-commands'], FAKE['/api/v2/quick-commands/house'], _QUICK_DESK = _quick()
# Routines › Built in (7 Dec): what Logos understands by itself and the household's own wordings, as
# gateway/understood_api.py answers: the real model (gateway/understood.py, its checks against the made-up house
# above), the wordings kept here in memory (POST /__understood starts again). checks/routines_built_in.mjs.
from gateway import understood as _und
def _understood_seed():
    return [{'id': 'w0000aa01', 'say': "what's the hour", 'means': 'basic.time', 'by': 'gary', 'at': 1795300000.0}]
UNDERSTOOD = {'wordings': _understood_seed(), 'many': False, 'rivers': [], 'asked': []}
# POST /__understood/many: this person manages two households (7 Dec, the picker); each has its own wordings, and
# every call's ?household= is kept in 'asked' (GET /__understood/asked).
def _und_list(hid):
    return UNDERSTOOD['rivers'] if hid == 'rivers' else UNDERSTOOD['wordings']
def understood_view(hid=''):
    q = FAKE['/api/v2/quick-commands']
    hid = hid if UNDERSTOOD['many'] and hid in ('household', 'rivers') else 'household'
    many = [{'id': 'household', 'name': 'Household'}, {'id': 'rivers', 'name': 'The Rivers'}] if UNDERSTOOD['many'] else []
    return {'household': hid, 'households': many, 'can_edit': True, 'house': True, 'enabled': True,
            'kinds': _und.catalogue_view(), 'blanks': _und.blanks_view(), 'max': _und.MAX_WORDINGS,
            'wordings': [_und.wording_view(w) for w in _und_list(hid)], 'commands': q['commands'] if hid == 'household' else [],
            # 7 Dec: what was heard and not understood, and the phrases left to the agent (the end of Ready-made).
            'heard': q['heard'] if hid == 'household' else [],
            'blocked': [p for p in q['phrases'] if p['source'] == 'blocked'] if hid == 'household' else []}
def understood_api(method, p, body, hid=''):
    UNDERSTOOD['asked'].append(hid)
    hid = hid if UNDERSTOOD['many'] and hid in ('household', 'rivers') else 'household'
    ctx = _und.context(_QUICK_CAT[0], ['Shopping list', 'To do'], None, {}, _und_list(hid))
    if method == 'POST' and p == '/api/v2/understood/check':
        return 200, {'problem': _und.problem(body.get('say') or '', body.get('means') or '', ctx)}
    if method == 'POST' and p == '/api/v2/understood/wordings':
        why = _und.problem(body.get('say') or '', body.get('means') or '', ctx)
        if why: return 409, {'error': 'refused', 'message': why}
        new = {'id': 'w%08x' % (len(UNDERSTOOD['wordings']) + len(UNDERSTOOD['rivers']) + 0xbb00), 'say': _und.tidy(body['say']), 'means': body['means'], 'by': 'gary', 'at': 1795300000.0}
        _und_list(hid).append(new)
        return 200, {**understood_view(hid), 'id': new['id']}
    m = re.fullmatch(r'/api/v2/understood/wordings/(w[0-9a-f]{8})', p)
    if method == 'DELETE' and m:
        left = [w for w in _und_list(hid) if w['id'] != m.group(1)]
        if len(left) == len(_und_list(hid)): return 404, {'error': 'refused', 'message': 'That wording is no longer there.'}
        _und_list(hid)[:] = left
        return 200, understood_view(hid)
    return 404, {'error': 'not_found'}
# Routines that start with a phrase (6 Dec): Gary's agent has three, made by the real model (gateway/routines.py) as
# the gateway answers them: a timer then a line; one that is off, with a phrase that is also a quick command (the page
# warns); and one with a scene, lights and a last step for the agent, with two runs kept (one with a step that
# failed). Made-up scenes, rooms and lists. Changes are answered by the check's own stand-in (checks/routines_said.mjs).
def _routines():
    import tempfile
    from gateway import routines as _ro
    who = "Gary's agent"
    with tempfile.TemporaryDirectory() as d:
        st = _ro.Store({'HOME': d}, 'gary', clock=lambda: 1795300000.0)
        tea = st.create({'name': 'Tea time', 'trigger': {'kind': 'phrase', 'phrases': ["it's tea time", 'tea time']},
                         'steps': [{'kind': 'timer', 'seconds': 180, 'label': 'tea'}, {'kind': 'say', 'text': 'Your teas are ready'}]},
                        {'kind': 'agent', 'name': 'gary'})
        eggs = st.create({'name': 'Eggs', 'enabled': False, 'trigger': {'kind': 'phrase', 'phrases': ['start the eggs', 'film night']},
                          'steps': [{'kind': 'say', 'text': 'Eggs in.'}, {'kind': 'timer', 'seconds': 390, 'label': 'eggs'}, {'kind': 'say', 'text': 'Eggs are done.'}]},
                         {'kind': 'person', 'name': 'gary'})
        movie = st.create({'name': 'Movie time', 'trigger': {'kind': 'phrase', 'phrases': ['movie time']},
                           'steps': [{'kind': 'scene', 'scene': 'scene.lounge_relax', 'name': 'Relax', 'room': 'Lounge'},
                                     {'kind': 'lights', 'entities': ['area.kitchen'], 'names': {'area.kitchen': 'Kitchen'}, 'what': 'kitchen light', 'on': False},
                                     {'kind': 'ask_agent', 'text': 'what is on tonight'}]},
                          {'kind': 'person', 'name': 'gary'})
        r1 = st.run_start(movie['id'], 'speaker', 'phrase', movie['steps'])
        st.run_step(movie['id'], r1, 0, 'done'); st.run_step(movie['id'], r1, 1, 'failed', 'the house refused it or did not answer')
        st.run_step(movie['id'], r1, 2, 'handed')
        r2 = st.run_start(movie['id'], 'chat', 'phrase', movie['steps'])
        for i, o in enumerate(('done', 'done', 'handed')): st.run_step(movie['id'], r2, i, o)
        rows = [{**_ro.view(tea, who), 'warnings': [], 'runs': []},
                {**_ro.view(eggs, who), 'warnings': ['Same words as a household phrase: “film night” (Relax in the lounge · scene). This routine is done instead.'],
                 'clashes': [{'phrase': 'film night', 'other': 'Relax in the lounge · scene', 'kind': 'household'}], 'runs': []},
                {**_ro.view(movie, who), 'warnings': [], 'runs': st.runs(movie['id'])}]
    listing = {'routines': rows, 'agent': who, 'kinds': {'triggers': sorted(_ro.TRIGGERS), 'steps': sorted(_ro.STEPS)},
               'limits': {'routines': _ro.MAX_ROUTINES, 'phrases': _ro.MAX_PHRASES, 'steps': _ro.MAX_STEPS, 'name': _ro.MAX_NAME, 'phrase': _ro.MAX_PHRASE, 'say': _ro.MAX_SAY,
                          'label': _ro.MAX_LABEL, 'ask': _ro.MAX_ASK, 'item': _ro.MAX_ITEM, 'targets': _ro.MAX_TARGETS, 'timer_min': _ro.MIN_TIMER_S,
                          'timer_max': _ro.MAX_TIMER_S, 'wait_min': _ro.MIN_WAIT_S, 'wait_max': _ro.MAX_WAIT_S}}
    house = FAKE['/api/v2/quick-commands/house']
    options = {'scenes': house['scenes'], 'targets': [{**t, 'dimmable': True} for t in house['targets']], 'lists': ['Shopping list', 'To do'], 'off': {}}
    return listing, options
FAKE['/api/v2/agents/gary/routines/spoken'], FAKE['/api/v2/agents/gary/routines/spoken/options'] = _routines()
_b = io.BytesIO(); _w = wave.open(_b, 'wb'); _w.setframerate(22050); _w.setsampwidth(2); _w.setnchannels(1); _w.writeframes(b'\0\0' * 66150); _w.close(); SAMPLE = _b.getvalue()
# Sites the agents may reach (E6): made-up sites, enough of them for "Show more" (28 Nov).
_SITE = lambda h, **kw: {'host': h, 'port': 443, 'by': 'gary', 'at': 1795300000, **kw}
FAKE['/api/v2/network'] = {'requests': [], 'is_admin': True, 'agents': [
  {'name': 'gary', 'display_name': "Gary's agent", 'yours': True, 'household': 'household', 'people': ['gary'],
   'always': [_SITE(f'site{i:02d}.example.org') for i in range(1, 13)], 'once': [_SITE('docs.example.com', until=int(datetime.datetime.now().timestamp()) + 3000)],
   'deny': [_SITE('tracker.example.net', until=int(datetime.datetime.now().timestamp()) + 5 * 86400)]},
  {'name': 'household', 'display_name': 'Household agent', 'yours': True, 'household': 'household', 'people': ['gary', 'bela'],
   'always': [_SITE('weather.example.org')], 'once': [], 'deny': []}]}
# Settings › Household words (28 Nov): made-up names (checks/household_words.mjs answers its own PUTs).
FAKE['/api/v2/household-words'] = {'max': 100, 'words': [
  {'word': 'Zoé', 'heard_as': ['Zoey', 'Joey'], 'note': 'Sam’s sister'},
  {'word': 'Sam', 'heard_as': [], 'source': 'person'},
  {'word': 'Quill', 'heard_as': [], 'source': 'agent'}], 'names': {'count': 4, 'left_out': 0}}
FAKE['/api/v2/household-words/names'] = {'names': [{'name': 'Sam', 'from': 'person'}, {'name': 'Quill', 'from': 'agent'},
  {'name': 'Carnac', 'from': 'place'}, {'name': 'Zélie', 'from': 'birthday'}], 'left_out': []}
# Settings › Households (F50): the one household, as on an install that never made a second (checks/households.mjs).
FAKE['/api/v2/households'] = {'walls': True, 'saved': False, 'outside': [], 'addons': [], 'broken': '', 'households': [
  {'id': 'household', 'name': 'Household', 'first': True, 'agent': 'household', 'agent_name': 'Household agent', 'agent_state': 'running',
   'addons': {}, 'lists_mode': 'live', 'members': [{'username': 'bela', 'display_name': 'Béla'}, {'username': 'gary', 'display_name': 'Gary'}]}]}
# The rules agents follow (gateway/house_rules.py; checks/house_rules.mjs): kept and changed as the gateway would.
RULE_TOPICS = [{'title': 'Getting it right', 'text': 'Follow these every time.\n\n### Before you act\n\n- Say what you understood.'}, {'title': 'The calendar', 'text': 'Read it with `list_events`.'}]
HOUSE_RULES = {'text': '', 'pending': False}
def house_rules():
    return {'agents': [{'name': n, 'display_name': s, 'pending': HOUSE_RULES['pending'], 'stopped': False} for n, s in (('household', 'Household agent'), ('gary', "Gary's agent"))],
            'topics': [{**RULE_TOPICS[0], 'agents': ['household', 'gary']}, {**RULE_TOPICS[1], 'agents': ['gary']}],
            'house': {'text': HOUSE_RULES['text'], 'version': str(len(HOUSE_RULES['text'])), 'limit': 4000, 'by_name': 'Gary' if HOUSE_RULES['text'] else None, 'ts': 1790000000 if HOUSE_RULES['text'] else None}}
FAKE['/api/v2/agents/gary/settings/rules'] = {'name': 'gary', 'display_name': "Gary's agent", 'running': True, 'topics': RULE_TOPICS,
  'house': 'Write to us in British English.', 'memory': ['Likes short answers.']}
FAKE['/api/v2/agents/bela/settings/rules'] = {'name': 'bela', 'display_name': 'Béla’s agent', 'running': True, 'topics': RULE_TOPICS, 'house': ''}
# People (F38): an admin's view with someone invited and someone removed, one person's page, the admin actions.
import time as _time
_NOW = int(_time.time())
PEOPLE = {
  # Admin actions (4 Dec: a table on a wide screen, lines on a phone; grouped by day; each opens its detail).
  '/api/v2/people/audit': {'actions': [
    {'at': _NOW - 60, 'action': 'invite_accepted', 'by': 'Ann', 'by_username': 'ann', 'about': 'Ann', 'about_username': 'ann', 'detail': {}},
    {'at': _NOW - 600, 'action': 'admin_set_password', 'by': 'Gary', 'by_username': 'gary', 'about': 'Bob', 'about_username': 'bob', 'detail': {}},
    {'at': _NOW - 3600, 'action': 'person_invited', 'by': 'Gary', 'by_username': 'gary', 'about': 'Ann', 'about_username': 'ann',
     'detail': {'set_up': ['chat', 'calendar', 'household agent'], 'until': _NOW + 6 * 86400}},
    {'at': _NOW - 86400 - 100, 'action': 'update_user', 'by': 'Gary', 'by_username': 'gary', 'about': 'Bob', 'about_username': 'bob',
     'detail': {'role': 'member'}},
    {'at': _NOW - 86400 - 7200, 'action': 'household_admin_set', 'by': 'Gary', 'by_username': 'gary', 'about': 'Cléo', 'about_username': 'cleo',
     'detail': {'household': 'Household'}},
    {'at': _NOW - 3 * 86400, 'action': 'person_removed', 'by': 'Gary', 'by_username': 'gary', 'about': 'Dan', 'about_username': 'dan', 'detail': {}},
    {'at': _NOW - 40 * 86400, 'action': 'setup_wipe', 'by': '', 'by_username': '', 'about': '', 'about_username': '', 'detail': {}}]},
  '/api/v2/people/ann': {'username': 'ann', 'display_name': 'Ann', 'exportable': True, 'is_admin': False, 'is_you': False, 'created_at': (_NOW - 3600) * 1000,
    'last_login': (_NOW - 60) * 1000, 'state': 'active', 'busy': None, 'email': 'ann@example.org', 'removable': True, 'not_removable_because': None,
    'steps': [{'id': 'account', 'label': 'Account', 'state': 'ok', 'detail': 'Signed in for the first time'},
              {'id': 'chat', 'label': 'Chat account (the Logos chat)', 'state': 'ok', 'detail': '@ann:test, with the same password'},
              {'id': 'calendar', 'label': 'Calendar', 'state': 'ok', 'detail': 'Own calendar and Household, with the same password'},
              {'id': 'agent', 'label': 'Their agent', 'state': 'ok', 'detail': 'Running'},
              {'id': 'household', 'label': 'Household agent', 'state': 'failed', 'detail': 'It did not come back; see Agents'}],
    'visibility': {'own_agent': 'ann', 'uses': [{'name': 'ann', 'display_name': "Ann's agent", 'shared_with': [], 'household': False},
                                                {'name': 'household', 'display_name': 'Household agent', 'shared_with': ['Gary'], 'household': True}],
                   'reach': ['Chats in Logos: only with the people it is set to answer', 'Calendars: their own and Household (read and change), Gary (read only)'],
                   'reach_rows': [{'area': 'Chats in Logos', 'what': 'Only with the people it is set to answer'},
                                  {'area': 'Calendars', 'what': "Their own and their household's (read and change), Gary (read only)"},
                                  {'area': 'Never', 'what': "Your home network, the internet directly, the other agents' brains"}],
                   'seen_by': [{'what': "Ann's agent: its chats and its brain", 'who': ['Ann'], 'note': 'Admins get no exception.'},
                               {'what': 'Their own calendar', 'who': ['Gary: read and change'],
                                'note': 'Only the people of their household, never another household. Which agents read it: Settings › Who can see what.'}]},
    # 4 Dec: their role, household, what the viewer may change, the admin actions about them.
    'role': 'user', 'household_admin': [], 'household': {'id': 'household', 'name': 'Household', 'admins': ['bela']},
    'can': {'role': True, 'household_admin': True, 'password_reset': True},
    'history': [{'at': _NOW - 60, 'action': 'invite_accepted', 'by': 'Ann'}, {'at': _NOW - 1800, 'action': 'household_member_moved', 'by': 'Gary'},
                {'at': _NOW - 2400, 'action': 'invite_renewed', 'by': 'Gary'}, {'at': _NOW - 3600, 'action': 'person_invited', 'by': 'Gary'}]},
  '/api/v2/people/cleo': {'username': 'cleo', 'display_name': 'Cléo', 'is_admin': False, 'is_you': False, 'state': 'invited', 'busy': None, 'steps': [],
    'visibility': {'own_agent': None, 'uses': [], 'reach': [], 'seen_by': []}, 'invite': {'expires_at': _NOW + 6 * 86400, 'options': {}},
    'removable': False, 'not_removable_because': 'Cancel the invitation instead.'},
  '/api/v2/people/dan': {'username': 'dan', 'display_name': 'Dan', 'is_admin': False, 'is_you': False, 'state': 'removed', 'busy': None, 'steps': [],
    'visibility': None, 'removed': {'removed_at': _NOW - 7200, 'delete_after': _NOW + 29 * 86400, 'notes': [], 'agent': 'dan', 'by': 'Gary'}},
}
# Added to the people list (extra.json has Gary and Béla): what only an admin sees.
PEOPLE_ADMIN = {'is_admin': True,
    'invited': [{'username': 'cleo', 'display_name': 'Cléo', 'state': 'invited', 'invite_expires': _NOW + 6 * 86400}],
    'removed': [{'username': 'dan', 'display_name': 'Dan', 'state': 'removed', 'delete_after': _NOW + 29 * 86400},
                {'username': 'eve', 'display_name': 'Eve', 'state': 'removed', 'delete_after': _NOW + 12 * 86400},
                {'username': 'noor', 'display_name': 'Noor', 'state': 'removed', 'delete_after': _NOW + 20 * 86400},
                {'username': 'odile', 'display_name': 'Odile', 'state': 'removed', 'delete_after': _NOW + 25 * 86400}],
    'offers': {'chat': True, 'calendar': True, 'household': True, 'email': True, 'matrix_server': 'test'}}
# Export an agent (7 Dec; gateway/agent_export_api.py): Gary and Ann have an agent of their own; a file is ready two
# looks after it was asked for. What was posted is kept for the check to read (/__exports).
EXPORTS = {'gary': {'job': None, 'exports': [], 'looks': 0}, 'ann': {'job': None, 'exports': [{'id': 'aaaaaaaaaaaaaaaa', 'username': 'ann',
    'created': _NOW - 86400, 'expires': _NOW + 6 * 86400, 'by': 'Gary', 'bytes': 734003200, 'parts': []}], 'looks': 0}, 'posted': [], 'deleted': []}
# Settings › Spotify (8 Dec; gateway/spotify_api.py): Gary's own account, the household's speaker and the speakers Spotify
# offers now. POST /__spotify {set: {...}} or {reset: true} puts it in another state; GET /__spotify is what was sent.
def _spotify_start():
    return {'configured': True, 'can_configure': True, 'callback': '/api/v2/spotify/callback', 'account': {'name': 'Gary', 'premium': True, 'since': _NOW - 86400},
            'stale': False, 'household': 'Household', 'household_id': 'household', 'in_household': True, 'player': {'name': 'Echo Studio', 'id': 'd1'}, 'others': ['Béla'],
            'now': {'playing': True, 'device': 'Echo Studio', 'title': 'So What', 'by': 'Miles Davis'},
            # The Music widget on Home (GET /api/v2/widgets/music, POST /api/v2/spotify/control): what the household plays.
            'music': {'state': 'ok', 'configured': True, 'connected': True, 'anyone': True, 'summary': '', 'at': _NOW,
                      'now': {'title': 'So What', 'by': 'Miles Davis', 'device': 'Echo Studio', 'playing': True, 'whose': 'Gary'}},
            'devices': [{'id': 'd1', 'name': 'Echo Studio', 'type': 'Speaker', 'active': False, 'volume': 40},
                        {'id': 'd2', 'name': "Gary's phone", 'type': 'Smartphone', 'active': True, 'volume': 80}]}
SPOTIFY = {'state': _spotify_start(), 'sent': []}
def spotify_api(method, p, body):
    st = SPOTIFY['state']
    if p == '/__spotify':
        if method == 'GET': return 200, {'sent': SPOTIFY['sent'], 'state': st}
        if body.get('reset'): SPOTIFY['state'] = _spotify_start(); SPOTIFY['sent'] = []
        SPOTIFY['state'].update(body.get('set') or {}); return 200, {}
    if method == 'GET' and p == '/api/v2/spotify': return 200, {k: v for k, v in st.items() if k != 'music'}
    if method == 'GET' and p == '/api/v2/widgets/music': return 200, st['music']
    SPOTIFY['sent'].append({'method': method, 'path': p, **body})
    if method == 'PUT' and p == '/api/v2/spotify/app':
        if not re.fullmatch(r'[0-9a-f]{32}', str(body.get('client_id') or '')):
            return 400, {'error': 'refused', 'message': "That is not a Spotify Client ID: it is 32 letters and digits, on your app's page at developer.spotify.com."}
        st['configured'] = True; return 200, {'configured': True}
    if method == 'POST' and p == '/api/v2/spotify/connect':
        if not st['configured']: return 400, {'error': 'refused', 'message': 'Spotify is not set up here yet: that is done once, on this page.'}
        st.update(account={'name': 'Gary', 'premium': True, 'since': _NOW}, stale=False, devices=_spotify_start()['devices']); st.pop('devices_error', None)
        return 200, {'url': '/#/settings/spotify?spotify=connected'}
    if method == 'PUT' and p == '/api/v2/spotify/player':
        if not st['account']: return 400, {'error': 'refused', 'message': 'Connect your Spotify first: the speakers are read from it.'}
        st['player'] = {'name': body.get('name'), 'id': body.get('id')} if body.get('name') else {}
        return 200, {'player': st['player']}
    if method == 'POST' and p == '/api/v2/spotify/control':
        m, n = st['music'], st['music'].get('now')
        if st.get('control_error'): return 502, {'error': 'music_premium', 'message': 'Spotify needs a Premium account to play here.'}
        if not n: return 409, {'error': 'nothing', 'message': 'Nothing is playing.'}
        a = body.get('action')
        if a in ('pause', 'resume'): n['playing'] = a == 'resume'
        elif a == 'next': n.update(title='Freddie Freeloader', playing=True)
        elif a == 'previous': n.update(title='So What', playing=True)
        m['summary'] = '' if n['playing'] else 'paused'
        return 200, m
    if method == 'DELETE' and p == '/api/v2/spotify':
        st.update(account=None, stale=False, devices=None); return 200, {'ok': True}
    return 404, {'error': 'not_found'}
def exports_api(method, p, body):
    m = re.fullmatch(r'/api/v2/people/([a-z-]+)/exports(?:/([0-9a-f]{16})(/download)?)?', p)
    if not m: return None
    who, eid, down = m.groups()
    if who not in EXPORTS or who in ('posted', 'deleted'):
        return 200, {'username': who, 'can': False, 'why_not': 'They have no agent of their own here.', 'min_passphrase': 10, 'keep_days': 7, 'job': None, 'exports': []}
    st = EXPORTS[who]
    if method == 'GET' and down: return 200, b'LOGOSAGX-not-a-real-export'
    if method == 'GET':
        if st['job'] and st['job']['state'] == 'running':
            st['looks'] += 1
            st['job']['label'] = 'Encrypting the file'
            if st['looks'] >= 2:
                st['job'] = {'state': 'done', 'label': 'Ready', 'id': 'bbbbbbbbbbbbbbbb'}
                st['exports'].insert(0, {'id': 'bbbbbbbbbbbbbbbb', 'username': who, 'created': _NOW, 'expires': _NOW + 7 * 86400, 'by': 'Gary', 'bytes': 52428800, 'parts': []})
        running = bool(st['job'] and st['job']['state'] == 'running')
        return 200, {'username': who, 'can': not running, 'why_not': None, 'min_passphrase': 10, 'keep_days': 7, 'job': st['job'], 'exports': st['exports']}
    if method == 'POST':
        EXPORTS['posted'].append({'who': who, **body})
        if len(str(body.get('passphrase') or '')) < 10: return 400, {'error': 'refused', 'message': 'Choose a passphrase of at least 10 characters.'}
        st['job'] = {'state': 'running', 'label': 'Copying its brain, memories, photos and documents'}; st['looks'] = 0
        return 202, {'ok': True, 'job': st['job']}
    if method == 'DELETE' and eid:
        st['exports'] = [e for e in st['exports'] if e['id'] != eid]; EXPORTS['deleted'].append(eid)
        if st['job'] and st['job'].get('id') == eid: st['job'] = None
        return 200, {'ok': True}
    return 404, {'error': 'not_found'}
PEOPLE_POST = {'/api/v2/people': (201, {'username': 'ella', 'token': 'TESTTOKEN-not-a-secret', 'expires_at': _NOW + 7 * 86400}),
               '/auth/reset/check': (200, {'display_name': 'Ann', 'username': 'ann', 'reset_by': 'Gary', 'expires_at': _NOW + 86400, 'min_password': 10}),
               '/auth/reset/accept': (200, {'ok': True, 'username': 'ann'}),
               '/auth/invite/check': (200, {'display_name': 'Ella', 'username': 'ella', 'invited_by': 'Gary', 'expires_at': _NOW + 7 * 86400,
                                            'min_password': 10, 'chat_id': '@ella:test', 'calendar': True}),
               '/auth/invite/accept': (200, {'ok': True, 'username': 'ella', 'steps': [{'id': 'account', 'label': 'Account', 'state': 'ok', 'detail': 'Signed in for the first time'},
                                                                                     {'id': 'chat', 'label': 'Chat account (the Logos chat)', 'state': 'ok', 'detail': '@ella:test'}]})}
# The Calendar screen (27 Nov): events around today, so every range asked for has something in it.
def _cal_events():
    D = lambda n: (today + datetime.timedelta(days=n)).isoformat()
    E = lambda i, cal, title, start, end, **kw: {'id': f'{cal}/{i}.ics', 'calendar': cal, 'title': title, 'start': start, 'end': end,
                                               'all_day': len(start) == 10, 'location': '', 'notes': '', 'repeats': False, **kw}
    return [
        E('call-jo', 'bela', 'Call Jo', f'{d} 15:00', f'{d} 15:30', read_only=True),
        E('bins', 'household', 'Rubbish bins', D(0), D(1), repeats=True, notes='Green bin this week.'),
        E('dentist', 'personal', 'Dentist', f'{D(1)} 10:30', f'{D(1)} 11:15', location='12 High Street https://maps.app.goo.gl/abc', notes='Bring the form.'),
        E('standup', 'personal', 'Standup', f'{D(1)} 09:00', f'{D(1)} 09:15'),
        E('lunch', 'household', 'Lunch with Jo', f'{D(1)} 12:30', f'{D(1)} 14:00'),
        E('violin', 'bela', 'Violin lesson', f'{D(1)} 17:00', f'{D(1)} 18:00', read_only=True),
        # Long words, places and notes (made up): the Day view shows them whole (27 Nov).
        E('parents', 'household', "Parents' evening at Exampleton Primary: Year 3 reading progress and the spring trip to the science museum",
          f'{D(1)} 18:30', f'{D(1)} 19:45', location='Exampleton Primary School, Main Hall (use the side gate on Sample Lane after 6 pm)',
          notes='Bring the signed trip form and the reading record.\nAsk about the after-school chess club and whether there is still a place on Thursdays.\nParking is full by 6:15, so walk if it is dry.'),
        E('boiler', 'personal', 'Boiler service: engineer arriving some time between eight and noon, please leave the side door unlocked',
          f'{D(1)} 08:00', f'{D(1)} 12:00', notes='Reference BX-40417. Call the office if nobody has turned up by 11:30.'),
        E('sam-bday', 'bela', "Sam's birthday", D(3), D(4), repeats=True, read_only=True),
        E('away', 'household', 'Weekend away', D(5), D(7), location='Sampleville'),
        # Several days, across a week's end (28 Nov: one bar across them in the month).
        E('guests', 'household', 'Jo staying', D(-2), D(5)),
        E('yoga', 'personal', 'Yoga', f'{D(-2)} 18:00', f'{D(-2)} 19:00'),
        E('quiz', 'other', 'Pub quiz with Sam', f'{D(2)} 20:00', f'{D(2)} 22:00'),
        E('dinner', 'personal', 'Team dinner', f'{D(9)} 19:30', f'{D(9)} 22:00'),
        # Timed, over several days ("Ends on"): one bar too (an agent's request, 30 Nov).
        E('trip', 'personal', 'Work trip', f'{D(8)} 18:00', f'{D(10)} 11:00', location='1 Example Street, Exampleton'),
        E('flight', 'bela', 'Flight to Lyon', f'{D(12)} 07:10', f'{D(12)} 09:55', read_only=True),
    ]
def calendar_range(q):
    a, b = q.get('start', [d])[0], q.get('end', [d])[0]
    ev = [e for e in _cal_events() if e['start'][:10] <= b and (e['end'] or e['start'])[:10] >= a]
    return {'start': a, 'end': b, 'today': d, 'agent': 'gary', 'can_change': ['personal', 'household', 'other'] + [t['key'] for t in TYPES], 'busy': [],
            'events': ev + [e for t in TYPES for e in t['events'] if a <= d <= b],
            'calendars': [{'key': 'personal', 'name': 'Your own calendar', 'busy_only': False}, {'key': 'household', 'name': 'Household', 'busy_only': False},
                          {'key': 'other', 'name': 'Other', 'busy_only': False}]
                         + [{'key': t['key'], 'name': t['name'], 'busy_only': False, 'extra': True, 'colour': t['colour'], 'mine': True} for t in TYPES]
                         + [{'key': 'bela', 'name': 'Béla', 'busy_only': False}]}
# Event types (3 Dec): the calendars a person adds on the Calendar screen, kept until ?reset=1. A new one gets two
# made-up events today, so deleting it has something to move or delete; TYPE_POSTS is what the page sent.
TYPES, TYPE_POSTS = [], []
def types_out():
    return {'types': [{k: t[k] for k in ('key', 'name', 'colour', 'shared_with', 'agents_too')} | {'owner': 'gary', 'mine': True} for t in TYPES],
            'people': [{'username': 'gary', 'name': 'Gary', 'agent': True}, {'username': 'bela', 'name': 'Béla', 'agent': True},
                       {'username': 'sam', 'name': 'Sam', 'agent': True}, {'username': 'jo', 'name': 'Jo', 'agent': False},
                       {'username': 'robin', 'name': 'Robin', 'agent': True}, {'username': 'alexandra', 'name': 'Alexandra', 'agent': True}]}
def types_change(what, b):
    TYPE_POSTS.append([what, b])
    if what == 'save':
        name = str(b.get('name') or '').strip()
        if any(t['name'].lower() == name.lower() and t['key'] != b.get('key') for t in TYPES): return 400, {'error': 'refused', 'message': f'There is already one called {name}.'}
        if b.get('key'):
            t = next(t for t in TYPES if t['key'] == b['key']); t.update(name=name, shared_with=b.get('shared_with', t['shared_with']), agents_too=b.get('agents_too', t['agents_too']))
            return 200, {'key': t['key'], **types_out()}
        key = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') + '-ab12'
        TYPES.append({'key': key, 'name': name, 'colour': b.get('colour') or '#e11d48', 'shared_with': b.get('shared_with') or [], 'agents_too': b.get('agents_too') or [],
                      'events': [{'id': f'{key}/{i}.ics', 'calendar': key, 'title': f'{name} thing {i}', 'start': f'{d} 1{i}:00', 'end': f'{d} 1{i}:30', 'all_day': False,
                                  'location': '', 'notes': '', 'repeats': False} for i in (1, 2)]})
        return 200, {'key': key, **types_out()}
    t = next((t for t in TYPES if t['key'] == b.get('key')), None)
    if not t: return 400, {'error': 'refused', 'message': 'Only the person who made it empties or deletes it, on the Calendar screen.'}
    if b.get('events') == 'count': return 200, {'calendar': t['key'], 'events': len(t['events'])}
    TYPES.remove(t)
    return 200, {'calendar': t['key'], 'events': len(t['events']), **({'moved_to': b['to']} if b.get('events') == 'move' else {'deleted': True}), **types_out()}
# Agent settings (E6): Gary's agent, its soul, two models, the chat settings; a restart that goes well.
SOUL = "# General\n\nYou are a peer assistant.\n\n## Avoid\n\nNo emojis. No sycophancy.\n"
FAKE['/api/v2/agents/gary/settings'] = {'name': 'gary', 'display_name': "Gary's agent", 'shared': False, 'pending': False, 'apply': {'state': 'idle'},
  'soul': {'text': SOUL, 'default': SOUL, 'custom': False, 'limit': 8000, 'total': 24000, 'total_limit': 40000,
           'history': [{'id': '20261127T101500Z-ab12', 'ts': 1795342500, 'by': 'gary', 'chars': 40, 'what': 'edited'},
                       {'id': '20261127T101459Z-cd34', 'ts': 1795342499, 'by': '', 'chars': len(SOUL), 'what': 'default'}]},
  'changes': [{'ts': 1795342600, 'by': 'robin', 'by_name': 'Robin', 'action': 'stop'},
              {'ts': 1795342500, 'by': 'gary', 'by_name': 'Gary', 'what': ['soul', 'model']}],
  'model': {'default': 'qwen/qwen3.6-35b-a3b', 'context_length': 65536, 'vision': True, 'local': True, 'custom': False, 'locked': None, 'server_up': True,
            'definition': {'default': 'qwen/qwen3.6-35b-a3b', 'context_length': 65536}, 'context_choices': [16384, 32768, 65536, 96512, 131072],
            'choices': [{'id': 'qwen/qwen3.6-35b-a3b', 'vision': True, 'max_context': 262144, 'loaded': True, 'loaded_context': 96512},
                        {'id': 'google/gemma-3-12b', 'vision': True, 'max_context': 131072, 'loaded': False, 'loaded_context': None}]},
  'chat': {'display_name': {'value': "Gary's agent", 'default': "Gary's agent", 'locked': None},
           'voice_echo': {'value': False, 'default': False, 'locked': None}},
  'subagents': {'value': False, 'default': False, 'locked': None},
  'day': {'timezone': {'value': 'Europe/London', 'default': 'Europe/London', 'locked': None},
          'session_reset': {'on': True, 'hour': 3, 'default': {'on': True, 'hour': 3}, 'locked': None},
          'tidy': {'on': True, 'time': '01:40', 'default': {'on': True, 'time': '01:40'}, 'locked': None}},
  'web_confirm': {'value': True, 'default': True, 'locked': None}}
# The Household agent's settings too (one agent bar, 28 Nov: switching agent on Settings keeps you on Settings).
FAKE['/api/v2/agents/gary/settings']['model']['floor'] = {'fixed': 50240, 'estimated': False, **{k: PROMPT_NEED[k] for k in ('context_min', 'context_comfortable', 'window_min', 'window_comfortable')}}
FAKE['/api/v2/agents/household/settings'] = {**{k: v for k, v in FAKE['/api/v2/agents/gary/settings'].items() if k != 'web_confirm'}, 'name': 'household', 'display_name': 'Household agent', 'shared': True,
  'chat': {'display_name': {'value': 'Household agent', 'default': 'Household agent', 'locked': None},
           'voice_echo': {'value': False, 'default': False, 'locked': None},
           'speaker_think': {'value': 'asked', 'default': 'asked', 'locked': None}}}
# How fast the house speaker answered, the last 7 days (gateway/voice_timing.py summary), for Settings › Metrics.
# Settings › Health (4 Dec): logos doctor's checks as gateway/health.py words them, from made-up doctor lines.
from gateway import health as _health
_HEALTH_ROWS = _health.rows_of([
    {'status': 'PASS', 'label': 'Backup export', 'detail': 'last success x (3 h ago)'},
    {'status': 'PASS', 'label': 'Model guard', 'detail': ''},
    {'status': 'WARN', 'label': 'Disk /', 'detail': '9.0 GB free of 100 GB (9%)'},
    {'status': 'PASS', 'label': 'Sandbox alex', 'detail': ''}, {'status': 'FAIL', 'label': 'Sandbox household', 'detail': ''},
    {'status': 'PASS', 'label': 'Secrets alex', 'detail': ''}, {'status': 'PASS', 'label': 'Last deploy', 'detail': ''},
    {'status': 'SKIP', 'label': 'Speaker voices (logos-tts)', 'detail': ''}, {'status': 'PASS', 'label': 'Python', 'detail': ''}])
HEALTH = {'ran_at': _NOW - 3600, 'by': 'schedule', 'rows': _HEALTH_ROWS, 'counts': _health.counts(_HEALTH_ROWS),
          'running': False, 'wait_s': 0, 'every_h': 6}
HEALTH_RUNS = []
# Settings › Backups (13 Dec): gateway/backups.py's status, made up. GET /api/v2/backups?set=ok|late|failed|never|machines
# picks which the page sees next (machines: ok with a Proxmox node whose backup failed; same_disk, other_disk: ok, with
# the folder on the machine's own disk or another disk in it; the others are on a network share).
def _backups(state='ok'):
    d = {'state': 'ok', 'installed': True, 'running': False, 'last_ok': _NOW - 3 * 3600, 'age_h': 3.0, 'last_failed': None,
         'next_run': _NOW + 9 * 3600, 'folder': '/mnt/backup-share', 'bytes': 183_551_101, 'files': 20,
         'agents': ['bela', 'gary', 'household'], 'late_h': 26, 'failed_h': 50, 'machines': [], 'wait_s': 0,
         'where': 'network', 'time': '01:30', 'keep': 1, 'keeps': [1, 7, 30], 'copies': 1}
    if state == 'same_disk': d.update(where='same_disk', folder='/home/logos/backup-export')
    if state == 'other_disk': d.update(where='other_disk', folder='/media/usb-backup')
    if state == 'late': d.update(state='late', last_ok=_NOW - 30 * 3600, age_h=30.0)
    if state == 'failed': d.update(state='failed', last_ok=_NOW - 27 * 3600, age_h=27.0, last_failed=_NOW - 3 * 3600)
    if state == 'never': d.update(state='never', last_ok=None, age_h=None, bytes=None, files=None, agents=[])
    if state == 'machines': d['machines'] = [{'name': 'Proxmox · pve', 'ran': _NOW - 5 * 3600, 'ok': True, 'detail': ''},
                                             {'name': 'Proxmox · pve2', 'ran': _NOW - 9 * 86400, 'ok': False, 'detail': 'late'}]
    return d
BACKUPS = _backups()
# Settings › Backups › Agents (13 Dec, stage 3): gateway/backups.py agents_overview, made up. GET /api/v2/backups/agents?set=
# none (each agent in the backup, nothing else), copies (Dan removed, in the backup; a copy of Béla's from before an import,
# made since), exports (Ann has a file made yesterday), all (copies and exports) picks what the page sees next.
_ALL_PARTS = ['brain', 'memories', 'files', 'conversations']
def _bk_row(u, name, **kw):
    r = {'username': u, 'display_name': name, 'agent': u, 'removed': False, 'parts': _ALL_PARTS, 'exports': {'count': 0}, 'kept': [],
         'open': True, 'self': u == 'gary', 'put_back': None, 'in_backup_kept': 0}
    r.update(kw); return r
def _backups_agents(state='all'):
    rows = {'ann': _bk_row('ann', 'Ann', parts=['brain', 'memories', 'conversations']), 'bela': _bk_row('bela', 'Béla'), 'gary': _bk_row('gary', 'Gary', agent_name='Quill')}
    if state in ('exports', 'all'):
        rows['ann']['exports'] = {'count': 1, 'newest': _NOW - 86400, 'oldest': _NOW - 86400, 'expires': _NOW + 6 * 86400}
    if state in ('copies', 'all'):
        rows['bela'].update(kept=[{'why': 'import', 'made': _NOW - 3600, 'kept_until': _NOW + 30 * 86400 - 3600, 'bytes': 52428800, 'in_backup': False}], put_back='copies')
        rows['dan'] = _bk_row('dan', 'Dan', parts=[], removed=True, put_back='people', in_backup_kept=1,
                              kept=[{'why': 'removed', 'made': _NOW - 2 * 86400, 'kept_until': _NOW + 28 * 86400, 'in_backup': True}])
    out = [rows[k] for k in ('ann', 'bela', 'gary')] + ([rows['dan']] if 'dan' in rows else [])
    out.append({'username': None, 'display_name': 'household', 'agent': 'household', 'removed': False, 'parts': _ALL_PARTS, 'exports': {'count': 0},
                'kept': [], 'open': False, 'self': False, 'put_back': None, 'in_backup_kept': 0})
    return {'finished': _NOW - 3 * 3600, 'agents': out, 'export_keep_days': 7, 'kept_days': 30}
BACKUPS_AGENTS = _backups_agents()
# Kept copies of an agent (agent_import_api.py), for the sheet the Agents rows open: Béla's one.
IMPORT_COPIES = {'bela': [{'id': 'cccccccccccccccc', 'made': _NOW - 3600, 'delete_after': _NOW + 30 * 86400 - 3600, 'bytes': 52428800, 'why': 'import'}]}
BACKUPS_NEXT = ['done']        # how a Back up now ends: ?set=failnext makes the next one fail
# Settings › Home connectors (7 Dec): as gateway/home_connectors.py view() answers, with made-up titles and spaces.
def _hc_fields(name, on):
    # as home_connectors.setup_view: a secret says only whether one is saved
    if name == 'jellyseerr':
        return [{'id': 'url', 'label': 'Address', 'kind': 'url', 'value': 'http://films.example' if on else ''},
                {'id': 'key', 'label': 'API key', 'kind': 'secret', 'saved': on},
                {'id': 'per_day', 'label': 'Requests a day, for each agent', 'kind': 'number', 'value': '10', 'least': 1, 'most': 50}]
    return [{'id': 'url', 'label': 'Address', 'kind': 'url', 'value': 'http://notes.example' if on else ''},
            {'id': 'email', 'label': 'Email', 'kind': 'text', 'value': 'logos@notes.example' if on else ''},
            {'id': 'password', 'label': 'Password', 'kind': 'secret', 'saved': False},
            {'id': 'spaces', 'label': 'Spaces on offer', 'kind': 'list', 'value': 'House notes, Holiday plans, Recipes' if on else ''}] if not on else [
            {'id': 'url', 'label': 'Address', 'kind': 'url', 'value': 'http://notes.example'},
            {'id': 'email', 'label': 'Email', 'kind': 'text', 'value': 'logos@notes.example'},
            {'id': 'password', 'label': 'Password', 'kind': 'secret', 'saved': True},
            {'id': 'spaces', 'label': 'Spaces on offer', 'kind': 'list', 'value': 'House notes, Holiday plans, Recipes'}]
HC_ASKED = []
def connectors_setup(method, name, body, test):
    if name not in ('jellyseerr', 'docmost'): return 404, {'error': 'not_found'}
    c = CONNECTORS[name]
    if method == 'DELETE':
        HC_ASKED.append(['delete', name])
        if name == 'jellyseerr': c.update(set_up=False, setup=_hc_fields('jellyseerr', False), recent=[])
        else:
            c.update(set_up=False, offered=[])
            for f in c['setup']:
                if f['id'] == 'spaces': f['value'] = ''
        return 200, CONNECTORS
    if test:
        HC_ASKED.append(['test', name])
        f = {x['id']: x for x in c['setup']}
        if not f['url'].get('value'): return 200, {'ok': False, 'words': 'Not set up yet.'}
        if 'down' in f['url']['value']: return 200, {'ok': False, 'words': 'It did not answer at that address.'}
        return 200, {'ok': True, 'words': 'Connected.' if name == 'jellyseerr' else 'Connected. 3 spaces found.'}
    HC_ASKED.append(['put', name, body])
    for f in c['setup']:
        if f['id'] in body:
            v = str(body[f['id']]).strip()
            if f['kind'] == 'url' and v and not v.startswith(('http://', 'https://')):
                return 400, {'error': 'The address starts with http:// or https://, with no login in it.'}
            if f['kind'] == 'secret': f['saved'] = f['saved'] or bool(v)
            else: f['value'] = v
            if f['id'] == 'per_day': c['per_day'] = int(v)
    f = {x['id']: x for x in c['setup']}
    done = all(x.get('saved') if x['kind'] == 'secret' else x.get('value') for x in c['setup'])
    c.update(set_up=done, problem='')
    if name == 'docmost': c['offered'] = [s.strip() for s in f['spaces']['value'].split(',') if s.strip()] if done else []
    return 200, CONNECTORS
def more_change(handler, method):
    """Settings › Home connectors: the added MCP servers (add, change, test, remove), as the real page's calls."""
    m = re.fullmatch(r'/api/v2/homelab/more(?:/([a-z0-9-]+))?(/test)?', handler.path.split('?')[0])
    if not m: return False
    body = json.loads(handler.rfile.read(int(handler.headers.get('Content-Length') or 0)) or b'{}') if method in ('POST', 'PUT') else {}
    rows = CONNECTORS.setdefault('more', [])
    row = next((r for r in rows if r['id'] == m.group(1)), None)
    def done(code, out): handler.send(code, json.dumps(out).encode(), 'application/json'); return True
    if m.group(2):
        return done(200, {'ok': True, 'words': 'Connected. 4 tools, 2 read only.'})
    if method == 'POST':
        if not str(body.get('url', '')).startswith('http'): return done(400, {'error': 'The address must start with http:// or https://, with no login in it.'})
        rows.append({'id': re.sub(r'[^a-z0-9]+', '-', body['name'].lower()).strip('-'), 'name': body['name'], 'url': body['url'], 'has_key': bool(body.get('key')), 'tools': 0, 'read_only': 0,
                     'access': [{'agent': a['name'], 'display_name': a['display_name'], 'level': 'none'} for a in CONNECTORS.get('agents', [])]})
        return done(200, CONNECTORS)
    if row is None: return done(404, {'error': 'not_found'})
    if method == 'DELETE': rows.remove(row); return done(200, CONNECTORS)
    for k in ('name', 'url'):
        if k in body: row[k] = body[k]
    if body.get('key'): row['has_key'] = True
    for a in row['access']:
        if a['agent'] in (body.get('access') or {}): a['level'] = body['access'][a['agent']]
    return done(200, CONNECTORS)


def _connectors():
    return {'jellyseerr': {'set_up': True, 'problem': '', 'per_day': 10, 'remove': 'Disconnect', 'setup': _hc_fields('jellyseerr', True), 'recent': [
              {'ts': _NOW - 1800, 'agent': 'household', 'who': 'Household agent', 'title': 'The Made-up Film (2021)', 'asked_by': 'Bela', 'known': False},
              {'ts': _NOW - 4000, 'agent': 'bela', 'who': "Béla's agent", 'title': 'Another Made-up Film (2024)', 'asked_by': 'bela', 'known': True},
              {'ts': _NOW - 90000, 'agent': 'household', 'who': 'Household agent', 'title': 'A Made-up Series (2019)', 'asked_by': '', 'known': False}]},
            'docmost': {'set_up': True, 'problem': '', 'offered': ['House notes', 'Holiday plans', 'Recipes'], 'remove': 'Stop offering spaces', 'setup': _hc_fields('docmost', True)},
            'agents': [{'name': 'bela', 'display_name': "Béla's agent", 'requests_today': 1, 'waiting': [], 'lowered': '', 'level': 'tell', 'top': 'tell', 'household': 'household',
                        'spaces': [{'id': 's-recipes', 'name': 'Recipes', 'by': 'bela', 'ts': _NOW - 3600}]},
                       {'name': 'gary', 'display_name': "Gary's agent", 'requests_today': 0, 'waiting': [], 'lowered': 'read', 'level': 'read', 'top': 'tell', 'household': 'household', 'spaces': []},
                       {'name': 'household', 'display_name': 'Household agent', 'requests_today': 1, 'waiting': ['Recipes'], 'lowered': '', 'level': 'read', 'top': 'read', 'household': 'household',
                        'spaces': [{'id': 's-notes', 'name': 'House notes', 'by': 'gary', 'ts': _NOW - 86400 * 3},
                                   {'id': 's-plans', 'name': 'Holiday plans', 'by': 'gary', 'ts': _NOW - 7200}]}]}
CONNECTORS = _connectors()
# Settings › Speaker › Private requests (4 Dec; gateway/speaker_private.py): on, Home's invitation to your own chat waiting.
SPEAKER_PRIVATE = {'on': True, 'available': True, 'agent': 'household', 'agent_name': 'Home', 'state': 'invited', 'room': '!own:test'}
FAKE['/api/v2/voice/timings'] = {'days': 7, 'turns': 46, 'paths': {
    'model': {'turns': 30, 'fillers': 9, 'answer_s': {'p50': 5.1, 'p90': 10.4, 'n': 30}, 'first_s': {'p50': 1.8, 'p90': 2.4, 'n': 30},
              'wake_s': {'p50': 4.2, 'p90': 6.0, 'n': 24}},
    'model_quick': {'turns': 26, 'fillers': 7, 'answer_s': {'p50': 4.6, 'p90': 8.9, 'n': 26}, 'first_s': {'p50': 1.8, 'p90': 2.2, 'n': 26}},
    'model_thinking': {'turns': 4, 'fillers': 2, 'answer_s': {'p50': 14.0, 'p90': 22.5, 'n': 4}, 'first_s': {'p50': 1.8, 'p90': 1.9, 'n': 4}},
    'quick': {'turns': 12, 'fillers': 0, 'answer_s': {'p50': 0.13, 'p90': 0.3, 'n': 12}, 'first_s': {'p50': 0.13, 'p90': 0.3, 'n': 12}},
    'timer': {'turns': 4, 'fillers': 0, 'answer_s': {'p50': 0.2, 'p90': 0.4, 'n': 4}, 'first_s': {'p50': 0.2, 'p90': 0.4, 'n': 4}}},
  'daily': [{'day': f'2026-11-{d:02d}', 'turns': 4 + d % 3, 'first_p50': 1.8, 'answer_p50': 4.0 + (d % 4)} for d in range(27, 31)]
           + [{'day': f'2026-12-0{d}', 'turns': 5, 'first_p50': 1.7, 'answer_p50': 5.1 - d * 0.5} for d in range(1, 4)]}
# Someone else's agent, stopped: an admin sees that and may start it (it is not in their own agents list).
FAKE['/api/v2/agents/bela/settings'] = {**FAKE['/api/v2/agents/gary/settings'], 'name': 'bela', 'display_name': 'Béla’s agent', 'state': 'stopped', 'can_power': True}
FAKE['/api/v2/agents/gary/settings/soul/20261127T101500Z-ab12'] = {'text': SOUL + "\nKeep it short.\n"}
FAKE['/api/v2/agents/gary/settings/apply'] = {'state': 'done', 'message': "Gary's agent is back, with the new settings.", 'seconds': 58, 'started': 1, 'finished': 59,
  'by': 'gary', 'lines': ['model: not checked or loaded (--no-model-load)', 'gary: Ready']}
# S6.6 Activity (30 Nov): made-up runs, as gateway/run_timeline.view answers: times, kinds and outcomes only.
# The dashboard (30 Nov): ?days=1|7|30; today's and yesterday's nine runs as before, then made-up earlier days (the
# same every time), the range before in short, messages per day and the AI computer's numbers.
def _timeline(agent, display, admin_view=False, days=2):
    import random
    now = int(datetime.datetime.now().timestamp()); mid = int(datetime.datetime.combine(today, datetime.time()).timestamp())
    at = lambda h, m=0: min(now - 60, mid + h * 3600 + m * 60)
    R = lambda start, seconds, kind, label, outcome, tools=0, why='', open=None, used=(): {'start': start, 'seconds': seconds, 'kind': kind, 'label': label,
        'outcome': outcome, 'why': why, 'tools': tools, 'open': None if admin_view else open, 'used': None if admin_view else list(used)}
    runs = [R(now - 40, None, 'chat', 'Chat reply', 'working', 1, open=f'#/chat/{agent}'),
            R(at(9, 30), 14, 'chat', 'Chat reply', 'done', 3, open=f'#/chat/{agent}/abc', used=['calendar', 'mail', 'web search']),
            R(at(8, 5), 2, 'chat', 'Chat reply', 'queued', why='ai_off', open=f'#/chat/{agent}'),
            R(at(7), 95, 'job', 'Morning briefing (weekdays)', 'done', 6, used=['calendar', 'mail', 'web search']),
            R(at(6, 40), 0, 'voice', 'House speaker', 'stopped'),
            R(at(3), 312, 'job', 'Tidy the brain (nightly)' if not admin_view else 'A routine someone asked for', 'failed', 12, why='ai_off'),
            R(at(0, 30), 41, 'noticeboard', 'Check messages from the other agents', 'done', 2),
            R(mid - 3 * 3600, 0, 'job', 'Daily question', 'missed'),
            R(mid - 5 * 3600, 63, 'chat', 'Chat reply', 'failed', 1, why='no_reply', open=f'#/chat/{agent}')]
    for n in range(2, 2 * days):                                   # earlier days: a few runs each, the same every time
        rnd, base = random.Random(n), mid - n * 86400
        runs.append(R(base + 7 * 3600, 60 + rnd.randint(0, 90), 'job', 'Morning briefing (weekdays)', 'failed' if n % 6 == 0 else 'done', rnd.randint(3, 8), why='ai_off' if n % 6 == 0 else ''))
        runs.append(R(base + 1800, 30 + rnd.randint(0, 30), 'noticeboard', 'Check messages from the other agents', 'done', 2))
        for c in range(rnd.randint(1, 4)):
            runs.append(R(base + (9 + 3 * c + rnd.randint(0, 2)) * 3600 + rnd.randint(0, 3000), 5 + rnd.randint(0, 120), 'chat', 'Chat reply',
                          'failed' if (n + c) % 9 == 0 else 'done', rnd.randint(0, 5), why='no_reply' if (n + c) % 9 == 0 else '', open=f'#/chat/{agent}'))
        if n % 3 == 0: runs.append(R(base + 18 * 3600 + 600, 4, 'voice', 'House speaker', 'done'))
        if n % 9 == 0: runs.append(R(base + 10 * 3600, 0, 'job', 'Daily question', 'missed'))
    since = mid - (days - 1) * 86400
    key = lambda n: (today - datetime.timedelta(days=n)).isoformat()
    shown = sorted([r for r in runs if r['start'] >= since], key=lambda r: -r['start'])
    before = [[r['start'], r['seconds'], r['kind'], r['outcome'], r['tools'], r['label']] for r in runs if r['start'] < since]
    return {'agent': agent, 'display_name': display, 'days': days, 'admin_view': admin_view, 'today': {'messages': 7}, 'since': since,
            'agents': [{'name': 'bela', 'display_name': "Béla's agent", 'yours': False}, {'name': 'gary', 'display_name': "Gary's agent", 'yours': True},
                       {'name': 'household', 'display_name': 'Household agent', 'yours': True}],
            'runs': shown, 'before': before,
            'checks': {key(0): 212, key(1): 288, **{key(n): 280 for n in range(2, 2 * days)}},
            'daily': {key(n): {'messages': 7 if n == 0 else 4 + n % 5} for n in range(2 * days)},
            'model': {key(n): {'off_min': 95.0 if n % 6 == 0 else 0.0, 'served': 40, 'waited': 6, 'wait_s': 40.0 * (3 + n % 4), 'wait_max': 30.0 + n} for n in range(2 * days)},
            # this agent's own requests to the model (gateway/agent_use.py)
            'use': {'window': 101376,
                    'now': {'requests': 61 * days, 'failed': 2, 'wait': 3.4, 'wait_max': 48.0, 'first_p50': 6.2, 'first_p90': 21.0, 'tps': 13.4,
                            'tok_in': 1830000 * days, 'tok_out': 41200 * days, 'fill_p50': 34, 'fill_max': 71},
                    'before': {'requests': 55 * days, 'failed': 1, 'wait': 5.0, 'wait_max': 60.0, 'first_p50': 7.0, 'first_p90': 25.0, 'tps': 12.9,
                               'tok_in': 1700000 * days, 'tok_out': 39000 * days, 'fill_p50': 31, 'fill_max': 66}}}
TIMELINES = {'gary': ("Gary's agent", False), 'household': ('Household agent', False), 'bela': ("Béla's agent", True)}
# What handled each request (6 Dec, gateway/request_record.py): with GET /__timeline/requests the household agent's
# timeline also has today's requests at the house speaker and a chat message Logos answered, each with who handled
# it and its stages, as run_timeline.view answers them; /__timeline/plain puts it back (checks/request_record.mjs).
TIMELINE_REQUESTS = [False]
def _request_rows(admin_view=False):
    now = int(datetime.datetime.now().timestamp())
    R = lambda ago, seconds, kind, label, outcome, handled, detail, steps, tools=0, why='', open=None: {
        'start': now - ago, 'seconds': seconds, 'kind': kind, 'label': label, 'outcome': outcome, 'why': why, 'tools': tools,
        'open': None if admin_view else open, 'used': None if admin_view else [], 'handled': handled, 'detail': detail, 'steps': steps}
    heard, name = 'Heard: 2.1 s of speech', 'Woken by its name'
    return [
        R(35, 0.3, 'voice', 'House speaker', 'done', 'logos', 'Done by Logos (quick command)',
          [heard, name, 'Logos did it: quick command', 'Answer: said aloud']),
        R(34, 7, 'voice', 'House speaker', 'done', 'agent', 'Answered by Household agent',
          [heard + '. Listened 14.9 s, stopped at the limit; dropped the last 11.6 s (quieter than the request)', name, 'Logos tried: timer, time, date or volume, routine, list, quick command, scene. None matched',
           'Handed to Household agent; the AI computer was on; “One moment.” said first; 2 tools used; it answered', 'Answer: said aloud'], tools=2),
        R(33, 0.4, 'voice', 'House speaker', 'failed', 'nobody', 'Not answered: the AI computer was busy with a game',
          [heard, name, 'Logos tried: timer, time, date or volume, routine, list, quick command, scene. None matched: it sounded like a quick command',
           'Not handed to Household agent: the AI computer was busy with a game', 'Answer: said aloud'], why='model_off_game'),
        R(32, 0, 'voice', 'House speaker', 'skipped', 'nobody', 'Not answered: it was heard without the wake word',
          ['Heard by the speaker', 'No wake word', 'Answer: nothing said'], why='no_wake_word'),
        R(31, 0.2, 'chat', 'Chat message', 'done', 'logos', 'Done by Logos (timer)',
          ['Logos did it: timer', 'Answer: in the chat'], open='#/chat/household')]
# What failed and why (7 Dec, gateway/failure_digest.py): the real arithmetic over made-up evidence for three agents
# (whoever manages Logos sees all three). GET /__digest/empty leaves nothing to count, /__digest/one counts the
# household agent alone (as its person would see), /__digest/full puts it back (checks/failure_digest.mjs).
from gateway import failure_digest as _fd, request_record as _rr
DIGEST = ['full']
def _digest(period):
    now = _time.time(); mid = _fd.midnight(now); y, b = mid - 86400 + 3600, mid - 2 * 86400 + 3600
    spoken = lambda agent, at, **kw: _rr.clean(_rr.speaker_record(agent=agent, device='pe1', at=at, seconds=0.4, **kw))
    game = lambda agent, at, sounded=False: spoken(agent, at, tried=['timer', 'quick_command'], sounded=sounded, end='off', reason='model_off_game')
    records = ([game('household', y + i, sounded=i < 3) for i in range(4)] + [game('gary', y + 10 + i) for i in range(2)]
               + [game('household', b + i) for i in range(4)]
               + [spoken('household', y + 100, tried=['quick_command'], sounded=True, end='ok', handed=True, model='on')]
               + [spoken('household', y + 200 + i, tried=['timer'], end='off') for i in range(2)]
               + [spoken('household', b + 200 + i, tried=['timer'], end='off') for i in range(5)]
               + [spoken('household', b + 300, tried=['timer'], end='slow', handed=True)]
               + [spoken('household', y + 400 + i, end='no_wake_word') for i in range(7)]
               + [spoken('bela', y + 500, end='refused', reason='voice_not_allowed')]
               + [game('household', max(mid, now - 33), sounded=True)])
    runs = {'household': [{'start': y + 7 * 3600, 'kind': 'job', 'outcome': 'failed', 'why': 'ai_off'},
                          {'start': b + 7 * 3600, 'kind': 'job', 'outcome': 'failed', 'why': 'ai_off'}],
            'gary': [{'start': y + 9 * 3600, 'kind': 'chat', 'outcome': 'failed', 'why': 'no_reply'}],
            'bela': [{'start': y + 3 * 3600, 'kind': 'job', 'outcome': 'missed', 'why': ''}]}
    step = lambda kind, outcome: {'kind': kind, 'by': 'logos', 'outcome': outcome, 'reason': ''}
    routines = [{'id': 'r00000001', 'at': y + 600, 'steps': [step('say', 'done'), step('scene', 'failed')]},
                {'id': 'r00000002', 'at': y + 900, 'steps': [step('scene', 'skipped'), step('lights', 'done')]}]
    agents = {'bela': "Béla's agent", 'gary': "Gary's agent", 'household': 'Household agent'}
    if DIGEST[0] == 'one': agents = {'household': 'Household agent'}
    items = _fd.from_records(records) + [i for a, rs in runs.items() for i in _fd.from_runs(a, rs)] + _fd.from_routines('household', routines)
    if DIGEST[0] == 'empty': items, records = [], []
    before, since, until = _fd.window(period, now)
    day = lambda ts: _time.strftime('%Y-%m-%d', _time.localtime(ts + 3600))
    out = _fd.digest(period=period, now=now, agents=agents, items=items, known_from={'speaker': now - 14 * 86400},
                     seen={'speaker': sum(1 for r in records if since <= r['at'] < until and r['agent'] in agents) + (0 if DIGEST[0] == 'empty' else 34)},
                     model_days={} if DIGEST[0] == 'empty' else {day(mid - 86400): {'off_min': 95.0}, day(mid - 2 * 86400): {'off_min': 20.0}})
    out['agents'] = [{'name': n, 'display_name': d, 'yours': n != 'bela'} for n, d in agents.items()]
    return out
# Settings › Updates (30 Nov): one answer per state, chosen with GET /__updates/<state> (checks/updates_screen.mjs);
# "current" (up to date, the last update done) by default. Times in all three shapes the screen has to read: epoch
# seconds (the old fixture, shown as 21 Jan 1970 until 30 Nov), ISO (what logos-deploy writes) and epoch ms.
_now = datetime.datetime.now(datetime.timezone.utc)
_iso = lambda **kw: (_now - datetime.timedelta(**kw)).strftime('%Y-%m-%dT%H:%M:%SZ')
_OUT = ['Updating 1111111..2222222', 'Now at 2222222 (tagged deploy-20261130-213500).', 'Restarting the dashboard…', 'Services:',
        '  Model gateway: unchanged', 'Recreating household…'] + [f'  step {i}: a long line of output that wraps on a phone, /home/user/logos/gateway/ui/app.js and more' for i in range(40)]
_STEPS = ['Restart the dashboard (a few seconds)', 'Update the model gateway, noticeboard, voice, calendar, web reader and house service where they changed',
          "Refresh the agents' copy of the models.dev catalogue", 'Recreate agent household (about a minute without replies)']
_HIST = [{'state': 'done', 'finished': _iso(hours=3), 'before': '1111111aaaa', 'after': '2222222bbbb'},
         {'state': 'problems', 'finished': _iso(days=1, hours=2), 'before': '0000000cccc', 'after': '1111111aaaa'},
         {'state': None, 'finished': _iso(days=4), 'before': '9999999dddd', 'after': '0000000cccc'}]
_COMMITS = [{'sha': f'{i:07x}', 'subject': s, 'title': s.split(': ', 1)[-1][:1].upper() + s.split(': ', 1)[-1][1:]} for i, s in enumerate([
    'feat(ui): a calmer Updates screen', 'Lists board: drag a list to reorder it', 'fix: calendar colours in Paper & ink',
    'Phone tabs: the Lists tab fills in when lit', 'chore(deps): update example/image docker tag to v1.2.3', 'Home › Lights: brightness in steps of ten',
    'Agents: say when the AI computer is off', 'Notifications: mute a kind for a day', 'Settings: search finds Email too',
    'Calendar: a birthday shows the age', 'Speaker: a quieter voice at night', 'Chat: reply to a photo'], start=0xa1b2c3)]
UPDATES = {
  'current': {'running': False, 'output': ['Updating 5f20924..2a84892', 'Restarting the dashboard…', 'Updated.'], 'history': _HIST,
              'status': {'state': 'done', 'before': '1111111aaaa', 'after': '2222222bbbb', 'started': int(_now.timestamp()) - 3 * 3600 - 300,
                         'finished': int(_now.timestamp()) - 3 * 3600},
              'plan': {'before': '2222222bbbb', 'after': '2222222bbbb', 'commits': [], 'changed': 0, 'plan': {}, 'steps': [], 'running': ['household']}},
  'waiting': {'running': False, 'output': _OUT, 'history': _HIST,
              'status': {'state': 'done', 'before': '1111111aaaa', 'after': '2222222bbbb', 'started': _iso(hours=3, minutes=5), 'finished': int(_now.timestamp() * 1000) - 3 * 3600 * 1000},
              'plan': {'before': '2222222bbbb', 'after': '3333333cccc', 'commits': _COMMITS, 'changed': 14,
                       'plan': {'package': False, 'image': True, 'units': False, 'dashboard': True, 'agents': ['gary', 'household']},
                       'steps': _STEPS, 'running': ['gary', 'household'], 'keep': {}, 'clear': []}},
  'running': {'running': True, 'output': _OUT[:5], 'history': _HIST,
              'status': {'state': 'running', 'before': '2222222bbbb', 'after': '3333333cccc', 'started': _iso(minutes=1), 'steps': _STEPS, 'step': 1}},
  'done': {'running': False, 'output': _OUT + ['', 'Health:', '  dashboard: OK', '  household: Ready', '', 'Updated.'], 'history': [
              {'state': 'done', 'finished': _iso(minutes=2), 'before': '2222222bbbb', 'after': '3333333cccc'}] + _HIST,
           'status': {'state': 'done', 'before': '2222222bbbb', 'after': '3333333cccc', 'started': _iso(minutes=4), 'finished': _iso(minutes=2), 'steps': _STEPS},
           'plan': {'before': '3333333cccc', 'after': '3333333cccc', 'commits': [], 'changed': 0, 'plan': {}, 'steps': [], 'running': ['household']}},
  'problems': {'running': False, 'output': _OUT + ['', 'Health:', '  dashboard: OK', '  household: Starting', '', 'Updated with problems (see above).'], 'history': [
              {'state': 'problems', 'finished': _iso(minutes=2), 'before': '2222222bbbb', 'after': '3333333cccc'}] + _HIST,
           'status': {'state': 'problems', 'before': '2222222bbbb', 'after': '3333333cccc', 'started': _iso(minutes=4), 'finished': _iso(minutes=2), 'steps': _STEPS},
           'plan': {'before': '3333333cccc', 'after': '3333333cccc', 'commits': [], 'changed': 0, 'plan': {}, 'steps': [], 'running': ['household']}},
}
# Going back (30 Nov): 1111111aaaa may be gone back to; 0000000cccc is before a bigger change (a migration).
_BACK = {'1111111aaaa': {'ok': True},
         '0000000cccc': {'ok': False, 'reason': "Can't go back past a bigger change: a database change in gateway/house_service.py",
                         'reasons': ['a database change in gateway/house_service.py', 'a stored format changes (version in gateway/local_cost.py)']}}
for _k in ('current', 'done', 'waiting'):
    UPDATES[_k]['back'] = dict(_BACK)
UPDATES['problems']['back'] = {**_BACK, '2222222bbbb': {'ok': True}}
UPDATES['problems-major'] = {**UPDATES['problems'], 'back': {**_BACK, '2222222bbbb': {
    'ok': False, 'reason': "Can't go back past a bigger change: Logos 1.x to 2.x", 'reasons': ['Logos 1.x to 2.x']}}}
BACK_PLANS = {
  '1111111aaaa': {'before': '2222222bbbb', 'after': '1111111aaaa', 'backwards': True, 'guard': [], 'changed': 3,
                  'commits': [{'sha': 'b0b0b0b', 'subject': 'Undo: Lists board: drag a list', 'title': 'Lists board: drag a list', 'undo': True},
                              {'sha': 'c1c1c1c', 'subject': 'Undo: fix: calendar colours', 'title': 'Calendar colours', 'undo': True}],
                  'plan': {'package': False, 'image': False, 'units': False, 'dashboard': True, 'agents': ['household']},
                  'steps': ['Restart the dashboard (a few seconds)'], 'running': ['household']},
  '2222222bbbb': {'before': '3333333cccc', 'after': '2222222bbbb', 'backwards': True, 'guard': [], 'changed': 1,
                  'commits': [{'sha': 'd2d2d2d', 'subject': 'Undo: Chat: reply to a photo', 'title': 'Chat: reply to a photo', 'undo': True}],
                  'plan': {'package': False, 'image': False, 'units': False, 'dashboard': True, 'agents': []},
                  'steps': ['Restart the dashboard (a few seconds)'], 'running': ['household']},
}
UPDATES_STATE = ['current']


def _updates_now(d):
    """The Updates answers as if made now, not when this server started (4 Dec: after a two-hour run "finished 2 minutes
    ago" read "2 hours ago" and updates_screen failed): every time in them moved on by the server's age."""
    age = datetime.datetime.now(datetime.timezone.utc) - _now
    lo, hi = _now.timestamp() - 30 * 86400, _now.timestamp() + 86400
    def move(v):
        if isinstance(v, dict): return {k: move(x) for k, x in v.items()}
        if isinstance(v, list): return [move(x) for x in v]
        if isinstance(v, str) and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', v):
            t = datetime.datetime.strptime(v, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc) + age
            return t.strftime('%Y-%m-%dT%H:%M:%SZ')
        if isinstance(v, int) and not isinstance(v, bool):
            if lo <= v <= hi: return v + int(age.total_seconds())
            if lo * 1000 <= v <= hi * 1000: return v + int(age.total_seconds() * 1000)
        return v
    return move(d)
ADVISOR_POSTS = []         # Claude Advisor: what the budget buttons sent ([path, body]), at /__advisor_posts
UPDATES_POSTS = []         # what the screen asked for: {} for Update now, {"to": ...} for Go back
# Skills (5 Dec, a screen of its own): made-up skills for the agents above, a library, one request and a small store.
def skills_fake(p, full):
    ags = FAKE['/api/v2/agents']['agents']
    me = next((a for a in ags if not a.get('shared')), ags[0])
    if p == '/api/v2/skills':
        if 'brief=1' in full: return {'library': 1}
        return {'admin': True, 'agents': [{'name': a['name'], 'display_name': a['display_name'], 'yours': True} for a in ags], 'unreadable': [],
                'skills': [{'agent': me['name'], 'name': 'bin-day', 'description': 'Work out which bin goes out this week.', 'made': _NOW - 9 * 86400, 'made_by': 'agent',
                            'made_from': 1, 'changed': 0, 'changes': 0, 'used': _NOW - 600, 'loads': 3, 'files': 0, 'readable': True, 'shared_id': 'bin-day-1a2b3c', 'library_id': ''},
                           {'agent': me['name'], 'name': 'plant-care', 'description': 'Remind about watering the plants, by kind.', 'made': _NOW - 4 * 86400, 'made_by': 'agent',
                            'made_from': 2, 'changed': 0, 'changes': 0, 'used': 0, 'loads': 0, 'files': 0, 'readable': True, 'shared_id': '', 'library_id': ''}],
                'library': [{'id': 'bin-day-1a2b3c', 'name': 'bin-day', 'description': 'Work out which bin goes out this week.', 'shared_by': 'sam', 'shared_by_name': 'Sam',
                             'from_agent': me['name'], 'from_agent_name': me['display_name'], 'shared_at': _NOW - 86400, 'version': 1, 'taken': [], 'may_unshare': True}]}
    if p == '/api/v2/skills/text': return {'text': '---\nname: plant-care\ndescription: Remind about watering the plants.\n---\n\n1. Ask which plants.\n2. Water weekly.\n', 'files': []}
    if p.startswith('/api/v2/skills/library/'): return {'name': 'bin-day', 'description': 'Work out which bin goes out this week.', 'text': '# Bin day\n\nGreen one week, black the next.\n',
                                                         'shared_by': 'sam', 'from_agent': me['name'], 'shared_at': _NOW - 86400, 'version': 1}
    if p == '/api/v2/skills/wanted':
        w = [{'id': 'a1b2c3d4e5', 'agent': me['name'], 'agent_name': me['display_name'], 'what': 'Track parcel deliveries from the tracking emails', 'why': 'Asked where a parcel was.',
              'first_at': _NOW - 7200, 'last_at': _NOW - 3600, 'count': 2, 'again': False, 'may_settle': True, 'store': ''}]
        return {'open': len(w)} if 'brief=1' in full else {'wanted': w}
    if p == '/api/v2/skills/store':
        sk = [{'slug': sl, 'name': n, 'description': de, 'category': c, 'icon': i, 'version': '1.0.0', 'author': 'Example authors', 'updated': '2026-11-20', 'in_library': ''}
              for sl, n, de, c, i in [('house-plant-watering', 'House plant watering', 'A simple watering routine for the house plants you name.', 'home', '🪴'),
                                      ('kitchen-unit-converter', 'Kitchen unit converter', 'Convert a recipe between cups, grams, millilitres and oven temperatures.', 'food', ''),
                                      ('packing-list', 'Packing list', 'Build a packing list for a trip from where, how long and what for.', 'travel', '🧳'),
                                      ('weekly-dinner-plan', 'Weekly dinner plan', 'Plan a week of dinners from what is already in the house.', 'food', '🍲')]]
        if 'brief=1' in full: return {'set': True, 'may_add': True, 'count': len(sk)}
        return {'set': True, 'name': 'Example skill store', 'may_add': True, 'skills': sk,
                'categories': [{'name': 'food', 'count': 2}, {'name': 'home', 'count': 1}, {'name': 'travel', 'count': 1}]}
    return None
EXTRA = json.load(open(os.path.join(HERE, 'extra.json'))) if os.path.exists(os.path.join(HERE, 'extra.json')) else {}
EXTRA.pop('/api/v2/updates', None)      # UPDATES above
# The daily question's next run is always tomorrow at 10:00 on this machine's clock (as the browser shows it), whatever day
# and zone the checks run in (a fixed date turned into "next Monday" once it had passed; 10:00 UTC read 20:00 at UTC+10).
for _job in (EXTRA.get('/api/v2/agents/gary/status') or {}).get('jobs', []):
    if _job.get('name') == 'daily-question':
        import datetime as _dt
        _t = _dt.date.today() + _dt.timedelta(days=1)
        _job['next_run'] = _dt.datetime.combine(_t, _dt.time(10)).astimezone().isoformat()
# The one Routines page (7 Dec): every routine Gary may see, as gateway/routines_api.handle_all answers. His agent's
# (the timed ones and the spoken ones above), the household agent's (his too), and Béla's agent's as an admin sees
# them: nothing she chose is named. Built when asked, from the fixtures above (a check may change those first).
def routines_home():
    _st = EXTRA.get('/api/v2/agents/gary/status') or {}
    _rt = EXTRA.get('/api/v2/agents/gary/routines') or {}
    spoken = lambda rows: [{**{k: v for k, v in r.items() if k != 'runs'}, 'last': (r.get('runs') or [None])[0], 'recent': (r.get('runs') or [])[:3]} for r in rows]
    J = lambda i, name, label, sched, ok=True, active=True, managed=True: {'id': i, 'name': name, 'label': label, 'schedule': sched, 'managed': managed,
         'active': active, 'next_run': None, 'last_run': f'{d}T03:00:10' if ok is not None else None, 'last_ok': ok}
    return {'agents': [
        {'name': 'bela', 'display_name': "Béla's agent", 'yours': False, 'editable': False, 'household': False, 'stopped': False, 'spoken_ok': True,
         'timed': {'built_in': {'briefing': {'enabled': True, 'weekdays': '06:30', 'weekends': '08:00'}}, 'paused': [],
                   'jobs': [J('d1', 'morning-briefing', 'Morning briefing (weekdays)', '30 6 * * 1-5'),
                            J('d2', '', 'A routine someone asked for', '0 12 * * *', managed=False)]},
         'spoken': [{'id': 'a0000000b01', 'enabled': True, 'steps': [{'kind': 'wait', 'by': 'logos'}, {'kind': 'say', 'by': 'logos'}],
                     'last': {'id': 'r0000b001', 'at': 1795300000, 'where': 'speaker', 'trigger': 'phrase', 'steps': [
                         {'kind': 'wait', 'by': 'logos', 'outcome': 'done', 'reason': ''}, {'kind': 'say', 'by': 'logos', 'outcome': 'done', 'reason': ''}]}}]},
        {'name': 'gary', 'display_name': "Gary's agent", 'yours': True, 'editable': True, 'household': False, 'stopped': False, 'spoken_ok': True,
         'timed': {'built_in': _rt.get('routines') or {}, 'paused': _rt.get('paused') or [], 'jobs': _st.get('jobs')},
         'spoken': spoken(FAKE['/api/v2/agents/gary/routines/spoken']['routines'])},
        {'name': 'household', 'display_name': 'Household agent', 'yours': True, 'editable': True, 'household': True, 'stopped': False, 'spoken_ok': True,
         'timed': {'built_in': {'digest': {'enabled': True, 'day': 0, 'time': '18:30'}}, 'paused': [],
                   'jobs': [J('h1', 'weekly-digest', 'Weekly digest', '30 18 * * 0'), J('h2', 'noticeboard-check', 'Read the noticeboard', '*/10 * * * *', ok=False)]},
         'spoken': []}]}
# Test on a routine (13 Dec), as POST …/routines/spoken/<id>/run answers: a run is kept at the top of its runs, where "test",
# every step done and the agent's step handed on (the page then shows it done); the routine named "Tea time" says what it said.
TEST_RUNS = []
def routine_test(aid):
    import time as _t
    rows = FAKE['/api/v2/agents/gary/routines/spoken']['routines']
    a = next((r for r in rows if r['id'] == aid), None)
    if a is None: return 404, {'error': 'refused', 'message': 'That routine is no longer there.'}
    if not a.get('enabled', True): return 409, {'error': 'refused', 'message': 'It is off. Turn it on to test it.'}
    TEST_RUNS.append(aid)
    rid = 'r%08x' % (0x70000000 + len(TEST_RUNS))
    steps = [{'kind': s['kind'], 'by': s.get('by', 'logos'), 'outcome': 'handed' if s['kind'] == 'ask_agent' else 'done', 'reason': ''} for s in a['steps']]
    a['runs'] = ([{'id': rid, 'at': _t.time(), 'where': 'test', 'trigger': 'phrase', 'steps': steps}] + (a.get('runs') or []))[:20]
    said = [s['text'] for s in a['steps'] if s['kind'] == 'say']
    return 200, {'reply': ' '.join(said) or 'Done.', 'run': rid, 'asked': any(s['kind'] == 'ask_agent' for s in a['steps'])}
# A routine someone asked the agent for, as GET /api/v2/agents/<agent>/jobs/<id> answers (7 Dec: changed on the
# Routines page). What was sent to change one is kept in JOB_EDITS (GET /__job_edits); POST /__job_edits starts again.
JOB_PROMPTS = {'5b621202444f': 'Ask Gary one question a day, to get to know him better.',
               'ea3114aa4471': 'Book a table for the birthday dinner.'}
JOB_SCHED = {'5b621202444f': {'kind': 'cron', 'expr': '0 10 * * *', 'run_at': '', 'display': 'every day at 10am'},
             'ea3114aa4471': {'kind': 'once', 'expr': '', 'run_at': '2026-11-27T14:37:00+05:00', 'display': 'once at 2026-11-27 14:37'}}
JOB_EDITS = []
def job_detail(jid):
    job = next((j for j in (EXTRA.get('/api/v2/agents/gary/status') or {}).get('jobs', []) if j['id'] == jid), None)
    if job is None or job.get('managed'): return 404, {'error': 'not_found'}
    return 200, {'id': jid, 'name': job['name'], 'active': job['active'], 'last_run': job.get('last_run'), 'last_ok': job.get('last_ok'),
                 'prompt': JOB_PROMPTS.get(jid, ''), 'schedule': JOB_SCHED.get(jid) or {'kind': '', 'expr': '', 'run_at': '', 'display': job['schedule']},
                 'editable': True}
# "Posts in" on a job (10 Dec): where each of Gary's agent's jobs speaks and his chat's conversations, as GET
# /api/v2/agents/gary/job-places answers; POST …/jobs/<id>/place changes it as the gateway would (a conversation must be
# one of the chat's; a new one gets an id; the title "Fails" is not made). Kept until POST /__job_edits. The household
# agent's chat is a group: no choice there. checks/routines_posts_in.mjs.
def _job_places():
    return {'can': True, 'editable': True,
            'jobs': {'aaaaaaaaaaaa': {'place': 'main', 'thread': None, 'title': ''}, 'bbbbbbbbbbbb': {'place': 'silent', 'thread': None, 'title': ''},
                     'cccccccccccc': {'place': 'silent', 'thread': None, 'title': ''},
                     '5b621202444f': {'place': 'conversation', 'thread': '$study', 'title': 'Unit 4 revision'},
                     'ea3114aa4471': {'place': 'main', 'thread': None, 'title': ''}},
            'conversations': [{'thread': '$trip', 'title': 'The trip in May'}, {'thread': '$study', 'title': 'Unit 4 revision'}]}
JOB_PLACES = _job_places()
def job_place(jid, body):
    now = JOB_PLACES['jobs'].get(jid)
    if now is None: return 404, {'error': 'not_found', 'message': 'That routine is not there any more.'}
    if now['place'] == 'silent': return 400, {'error': 'silent', 'message': 'That one says nothing in the chat.'}
    where = body.get('where')
    if where == 'main': put = {'place': 'main', 'thread': None, 'title': ''}
    elif where == 'conversation':
        c = next((c for c in JOB_PLACES['conversations'] if c['thread'] == body.get('thread')), None)
        if c is None: return 400, {'error': 'unknown_conversation', 'message': 'That conversation is not in this chat.'}
        put = {'place': 'conversation', **c}
    elif where == 'new':
        title = ' '.join(str(body.get('title') or '').split())
        if not title or len(title) > 60: return 400, {'error': 'no_title', 'message': 'Give the conversation a title of up to 60 characters.'}
        if title == 'Fails': return 503, {'error': 'not_made', 'message': 'The conversation could not be made just now. Nothing was changed.'}
        c = {'thread': f"$new{len(JOB_PLACES['conversations'])}", 'title': title}
        JOB_PLACES['conversations'].insert(0, c)
        put = {'place': 'conversation', **c}
    else: return 400, {'error': 'invalid_request'}
    JOB_PLACES['jobs'][jid] = put
    return 200, {'ok': True, **put}
# The Lists screen (28 Nov): your personal lists and the shared ones, made up. It keeps changes until
# GET /api/v2/lists?reset=1 (each check starts with that). A list called "Fails" refuses every change.
def _lists_start():
    I = lambda text, done=False, **kw: {'text': text, 'done': done, 'due': kw.get('due', ''), 'details': kw.get('details', '')}
    return {'personal': True, 'lists': [
        {'name': 'Video games', 'kind': 'personal', 'items': [I('Hollow Knight'), I('Celeste', details='the farewell chapter'), I('Tetris', True)]},
        # Home Assistant's built-in shopping list: it can't leave Home Assistant, so no "Make mine" (4 Dec)
        {'name': 'Shopping list', 'kind': 'shared', 'id': 'todo.example_list', 'items': [I('Oat milk'), I('Lemons', due='2026-12-01'), I('Bread', True)],
         'movable': False, 'not_movable': "it's Home Assistant's built-in shopping list, which Logos can't remove"},
        {'name': 'To do', 'kind': 'shared', 'id': 'todo.example_todo', 'items': [I('Fix the shelf')]}]}
LISTS = _lists_start()
def lists_change(action, b):
    kind, name = b.get('kind') or None, b.get('name') or b.get('list') or ''
    found = [l for l in LISTS['lists'] if l['name'].lower() == name.lower() and (kind is None or l['kind'] == kind)]
    if action == 'create':
        shared = b.get('kind') == 'shared'
        LISTS['lists'].append({'name': name, 'kind': 'shared' if shared else 'personal', 'items': [], **({'id': 'todo.example_new'} if shared else {})})
        return 200, {'list': name, 'kind': 'shared' if shared else 'personal', 'created': True}
    if not found: return 409, {'error': 'refused', 'message': f"There is no list called '{name}'."}
    l = found[0]
    if l['name'] == 'Fails': return 409, {'error': 'refused', 'message': 'Home Assistant is not answering, so nothing was changed.'}
    item = (b.get('item') or '').strip()
    have = [i for i in l['items'] if i['text'].lower() == item.lower()]
    if action == 'add' or action == 'untick':
        if have: have[0]['done'] = False
        else: l['items'].append({'text': item, 'done': False, 'due': b.get('due') or '', 'details': b.get('details') or ''})
        return 200, {'list': l['name'], 'added': [item]}
    if action == 'tick': have[0]['done'] = True; return 200, {'list': l['name'], 'ticked': [have[0]['text']]}
    if action == 'remove': l['items'].remove(have[0]); return 200, {'list': l['name'], 'removed': [have[0]['text']]}
    if action == 'change':                  # its words, due date and notes, each alone ("" clears it; 4 Dec)
        LISTS.setdefault('changes', []).append({k: b[k] for k in ('list', 'item', 'new_title', 'due', 'details') if k in b})
        for k, f in (('new_title', 'text'), ('due', 'due'), ('details', 'details')):
            if b.get(k) is not None: have[0][f] = b[k]
        return 200, {'list': l['name'], 'changed': have[0]['text']}
    if action == 'reorder':                 # as the house service's move_item: just after another, or top / bottom
        LISTS.setdefault('reorders', []).append({k: b[k] for k in ('list', 'item', 'to', 'after', 'before') if k in b})
        it = have[0]; l['items'].remove(it)
        if b.get('to') == 'top': at = 0
        elif b.get('to') == 'bottom': at = len([i for i in l['items'] if not i['done']])
        else:
            near = [n for n, i in enumerate(l['items']) if i['text'] == (b.get('after') or b.get('before'))][0]
            at = near + (1 if b.get('after') else 0)
        l['items'].insert(at, it)
        return 200, {'list': l['name'], 'moved': it['text']}
    if action == 'rename':                  # the same list under another name (9 Dec); not onto another of its kind
        new = ' '.join((b.get('new_name') or '').split())
        if any(x is not l and x['kind'] == l['kind'] and x['name'].lower() == new.lower() for x in LISTS['lists']):
            return 409, {'error': 'refused', 'message': f"There is already a list called “{new}”."}
        if l.get('movable') is False:
            return 409, {'error': 'refused', 'message': f"“{l['name']}” can't be renamed here: {l['not_movable']}. It can be renamed in the Home Assistant app."}
        was, l['name'] = l['name'], new
        return 200, {'list': new, 'kind': l['kind'], 'renamed_from': was}
    if action == 'delete': LISTS['lists'].remove(l); return 200, {'deleted': l['name'], 'kind': l['kind']}
    if action == 'move':                    # all or nothing, as the house service (4 Dec); copy: the shared one stays
        if b['to'] == 'personal' and b.get('copy') is True:
            LISTS['lists'].append({'name': l['name'], 'kind': 'personal', 'items': [dict(i) for i in l['items']]})
            return 200, {'list': l['name'], 'kind': 'personal', 'copied_items': len(l['items']), 'shared_list_kept': True}
        if b['to'] == 'personal' and l.get('movable') is False:
            return 409, {'error': 'refused', 'message': f"“{l['name']}” can't be made yours: {l['not_movable']}. Nothing was changed. You can copy its items to a list of your own instead."}
        l['kind'] = b['to']
        if b['to'] == 'shared': l['items'] = [i for i in l['items'] if not i['done']]; l['id'] = 'todo.example_moved'
        else: l.pop('id', None)
        out = {'list': l['name'], 'kind': b['to']}
        if b['to'] == 'personal': out['shared_list_removed'] = True
        return 200, out
    return 400, {'error': 'refused', 'message': 'Unknown change.'}
# F47 phase 3, Files (30 Nov): made-up files in the household agent's vault, shown through gateway/vault_files.row_of (stdlib
# only), so the screen gets what the real endpoint sends. Pin, Delete and Restore change them (checks/vault_screen.mjs).
from gateway import vault_files as _vf
import base64 as _b64
_THUMB = _b64.b64encode(open(os.path.join(ASSETS, 'badge-96.png'), 'rb').read()).decode()
def _vfile(fid, name, mime, days_ago, size, who, caption='', title='', **kw):
    at = _NOW - int(days_ago * 86400)
    ext = os.path.splitext(name)[1].lower()
    return {'id': fid, 'name': name, 'mime': mime, 'size': size, 'kept_at': at, 'path': f'files/2026/11/{fid}{ext}', 'from': who,
            'caption': caption, 'seen': [{'at': at, 'from': who}], 'state': 'done', 'title': title or name, **kw}
def _vault_start():
    return {m['id']: m for m in [
        _vfile('a00000000001', 'IMG_2041.jpg', 'image/jpeg', 2, 2_400_000, 'Béla', 'the bin rota', 'Bin rota for December'),
        _vfile('a00000000002', 'School trip letter.pdf', 'application/pdf', 20, 182_000, 'Gary', '', 'School trip to the museum'),
        _vfile('a00000000003', 'Boiler service.pdf', 'application/pdf', 84, 96_000, 'Gary', 'receipt', 'Boiler service receipt'),
        _vfile('a00000000004', 'Lease.docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 120, 48_000, 'Gary', '', 'Flat lease', pinned=True),
        _vfile('a00000000005', 'Screenshot.png', 'image/png', 100, 310_000, 'Béla', '', 'Parcel tracking', state='expired', expired_at=_NOW - 9 * 86400, state_before='done'),
        # 4 Dec, the Vault's overview by type: one of each other kind, made up
        _vfile('a00000000006', 'Budget 2027.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 5, 64_000, 'Gary', 'next year', 'Household budget 2027'),
        _vfile('a00000000007', 'Meter readings.csv', 'text/csv', 9, 3_000, 'Béla', '', 'Meter readings'),
        _vfile('a00000000008', 'Voice memo.m4a', 'audio/mp4', 12, 1_200_000, 'Béla', 'shopping list', 'Voice memo'),
        _vfile('a00000000009', 'Holiday photos.zip', 'application/zip', 30, 8_400_000, 'Gary', '', 'Holiday photos'),
        _vfile('a0000000000a', 'Router settings.json', 'application/json', 40, 2_000, 'Gary', '', 'Router settings'),
        _vfile('a0000000000b', 'Warranty.txt', 'text/plain', 3, 1_000, 'Sam', 'kettle warranty', 'Kettle warranty'),
    ]}
VAULT = _vault_start()
def _vault_rows():
    thumbs = {'a00000000001', 'a00000000005'}
    return sorted((_vf.row_of(m, m['id'] in thumbs, _NOW) for m in VAULT.values()), key=lambda r: -r['sent_at'])
def vault_get(path, query):
    if path == '/api/v2/agents/household/files':
        return _vf.answer(_vault_rows())
    if path == '/api/v2/agents/household/files/thumbs':
        return {'thumbs': {i: _THUMB for i in query.get('ids', '').split(',') if i in ('a00000000001', 'a00000000005')}}
    if path == '/api/v2/agents/household/files/search':
        q = query.get('q', '').lower()
        hits = [m for m in VAULT.values() if any(q in str(m.get(k, '')).lower() for k in ('name', 'title', 'caption'))]
        meaning = 'bins' in q
        if meaning:
            hits = [VAULT['a00000000001']]
        if 'warranty' in q:                     # the note's words too (4 Dec: why each was found)
            hits = [VAULT['a0000000000b'], VAULT['a00000000003']]
        notes = {'a00000000001': 'Flat 5 puts the bins out on Tuesday.', 'a00000000003': '…the boiler warranty expires 2027…'}
        words = [w for w in re.findall(r'\w+', q) if len(w) > 1]
        rows = {r['id']: r for r in _vault_rows()}
        out = []
        for m in hits:
            matched = 'meaning' if meaning else 'words'
            snip = notes.get(m['id'], '') if meaning or m['id'] == 'a00000000003' else ''
            out.append({'id': m['id'], 'snippet': snip, 'matched': matched, 'why': _vf.why_matched(rows[m['id']], snip, matched, words)})
        return {'results': out, 'search': 'words only (meaning search is not set up)' if 'meter' in q else 'words and meaning', 'words': words}
    return None
def vault_post(path):
    m = re.match(r'^/api/v2/agents/household/files/([0-9a-f]{12})/(pin|unpin|delete|restore)$', path)
    if not m or m.group(1) not in VAULT:
        return None
    try:
        new, _ = _vf.changed_meta(VAULT[m.group(1)], m.group(2), 'gary', _NOW)
    except _vf.VaultError as e:
        return 400, {'error': 'files_unavailable', 'message': str(e)}
    VAULT[m.group(1)] = new
    return 200, {'ok': True, 'file': _vf.row_of(new, False, _NOW)}


# The Calendar app on a host of its own (calendar_app.py): the fake server always has one, a made-up name.
CAL_HOST_ENV = {'LOGOS_CALENDAR_HOST': 'calendar.example.org'}

# Passkeys (fingerprint or face sign-in, 5 Dec; checks/passkeys.mjs): off for every other check, so the login page and
# Settings are as they always were. POST /__passkeys {on, reset?} switches them on. This stand-in keeps what the page
# sends and checks the parts a page can get wrong (the challenge it answers, the origin, the kind of answer, the
# password rule); the signature and the rest are the real server's work (tests/gateway/test_passkeys.py).
import base64 as _pk_b64, secrets as _pk_secrets
PASSKEYS = {'on': False, 'list': [], 'recent': False, 'signed_out': False, 'challenges': {}, 'n': 0}
PK_PASSWORD = 'correct horse battery'
# The app lock (checks/app_lock.mjs; gateway/auth/app_lock.py is the real one, tests/gateway/test_app_lock.py its tests):
# this one device's lock (when, opened with a fingerprint or the PIN), whether this one session is on it and locked, the
# person's PIN and the wrong ones typed. While locked every /api/ path answers 423, counted in 'refused';
# POST /__passkeys {lock: {locked: true}} is "the time away has passed". It works with passkeys off too (a PIN lock).
LOCK = {'device': None, 'bound': False, 'locked': False, 'pin': '', 'fails': 0, 'refused': 0, 'seen': 0, 'hidden': 0}
LOCK_MODES = ('always', '5', '15', '60')
def _lock_state():
    d = LOCK['device'] if LOCK['bound'] else None
    return {'mode': d['mode'] if d else '', 'method': d['method'] if d else '', 'locked': bool(d and LOCK['locked']), 'device': 'ld_1' if d else '',
            'passkey': (d or {}).get('passkey') or '', 'has_pin': bool(LOCK['pin']), 'pin_left': max(0, 5 - LOCK['fails']), 'modes': list(LOCK_MODES),
            'passkeys': PASSKEYS['on'], 'named': True}
def _is_locked(): return not PASSKEYS['signed_out'] and _lock_state()['locked']
def _lock_refusal():
    now = _lock_state()
    return 423, {'error': 'locked', 'message': 'Logos is locked.', 'method': now['method'], 'has_pin': now['has_pin'], 'pin_left': now['pin_left']}
def _lock_password(body):
    if body.get('password'):
        if body['password'] != PK_PASSWORD: return _pk_no('invalid_password', 'That is not your password.', 403)
        PASSKEYS['recent'] = True
    if not PASSKEYS['recent']: return _pk_no('password_needed', 'Type your password first.', 403)
    return None
def lock_api(method, p, body, origin):
    if PASSKEYS['signed_out']: return 401, {'error': 'unauthenticated'}
    now = _lock_state()
    if p == '/auth/lock' and method == 'GET': return 200, now
    if p == '/auth/lock/seen':
        if now['locked']: return _lock_refusal()
        if body.get('hidden'):
            LOCK['hidden'] += 1
            if now['mode'] == 'always': LOCK['locked'] = True
        else: LOCK['seen'] += 1
        return 200, {'ok': True, 'mode': now['mode']}
    if p == '/auth/lock/begin':
        if not PASSKEYS['on']: return _pk_no('passkeys_off', 'Fingerprint sign-in is not switched on for this Logos.', 404)
        want = now['passkey'] if now['method'] == 'finger' else body.get('passkey')
        row = next((x for x in PASSKEYS['list'] if x['id'] == want), None)
        if not row or (now['locked'] and now['method'] != 'finger'): return _pk_no('not_here', 'This device has no fingerprint sign-in to lock Logos with. Add it in Settings › Sign-in first.', 404)
        handle, challenge = _pk_begin('lock', origin); PASSKEYS['challenges'][handle] += (row['id'],)
        return 200, {'handle': handle, 'publicKey': {'challenge': challenge, 'rpId': urllib.parse.urlsplit(origin).hostname or 'localhost', 'timeout': 300000,
                                                    'userVerification': 'required', 'allowCredentials': [{'type': 'public-key', 'id': row['credential_id']}]}}
    if p == '/auth/lock/finish':
        kept = PASSKEYS['challenges'].get(str(body.get('handle') or ''))
        if not _pk_answer_ok(body, 'lock', origin): return _pk_no('challenge_unusable', 'That took too long, or was already used. Try again.', 400)
        row = next((x for x in PASSKEYS['list'] if x['id'] == kept[3]), None)
        mode = body.get('mode')
        if mode is not None and mode not in LOCK_MODES: return _pk_no('bad_mode', 'Choose one of the times offered.', 400)
        if now['locked'] and (mode is not None or now['method'] != 'finger'): return _lock_refusal()
        if not row or row['credential_id'] != body['credential'].get('id'): return _pk_no('passkey_refused', "That is not this device's fingerprint sign-in.", 401)
        if mode is None and now['method'] != 'finger': return _pk_no('not_here', 'Not a fingerprint lock.', 404)
        row['last_used_at'] = int(_time.time())
        if mode is not None: LOCK['device'] = {'mode': mode, 'method': 'finger', 'passkey': row['id']}
        LOCK.update(bound=True, locked=False); return 200, _lock_state()
    if p == '/auth/lock/pin/unlock':
        mode = body.get('mode')
        if mode is not None and mode not in LOCK_MODES: return _pk_no('bad_mode', 'Choose one of the times offered.', 400)
        if now['locked'] and mode is not None: return _lock_refusal()
        if mode is None and not now['mode']: return _pk_no('not_locked', 'Logos is not locked on this device.', 409)
        if not LOCK['pin']: return _pk_no('no_pin', 'You have no PIN code yet. Set one in Settings › Sign-in.', 404)
        if LOCK['fails'] >= 5: return 403, {'error': 'pin_locked_out', 'message': 'Too many wrong PIN codes. Use your password instead.', 'pin_left': 0}
        if body.get('pin') != LOCK['pin']:
            LOCK['fails'] += 1; left = 5 - LOCK['fails']
            if left <= 0: return 403, {'error': 'pin_locked_out', 'message': 'Too many wrong PIN codes. Use your password instead.', 'pin_left': 0}
            return 401, {'error': 'wrong_pin', 'pin_left': left, 'message': f"That is not your PIN code. {left} {'try' if left == 1 else 'tries'} left."}
        LOCK['fails'] = 0
        if mode is not None: LOCK['device'] = {'mode': mode, 'method': 'pin', 'passkey': ''}
        LOCK.update(bound=True, locked=False); return 200, _lock_state()
    if now['locked']: return _lock_refusal()
    if p == '/auth/lock/pin':
        no = _lock_password(body)
        if no: return no
        if method == 'DELETE':
            LOCK['pin'] = ''
            if (LOCK['device'] or {}).get('method') == 'pin': LOCK.update(device=None, bound=False)
            return 200, _lock_state()
        pin = body.get('pin')
        if not (isinstance(pin, str) and re.fullmatch(r'[0-9]{4,8}', pin)): return _pk_no('bad_pin', 'A PIN code is 4 to 8 digits.', 400)
        if len(set(pin)) == 1 or pin in '0123456789' or pin in '9876543210': return _pk_no('weak_pin', 'Choose a PIN code that is not one digit repeated or a run like 1234.', 400)
        LOCK.update(pin=pin, fails=0); return 200, _lock_state()
    if p == '/auth/lock/device':
        d = LOCK['device']
        known = bool(d) and (body.get('device') == 'ld_1' or (d['method'] == 'finger' and body.get('passkey') == d['passkey']))
        if known and not LOCK['bound']: LOCK.update(bound=True, locked=False)
        return 200, {**_lock_state(), 'known': known}
    if p == '/auth/lock' and method == 'PUT':
        mode = body.get('mode')
        if mode != '' and mode not in LOCK_MODES: return _pk_no('bad_mode', 'Choose one of the times offered.', 400)
        if not now['mode']: return (_pk_no('proof_needed', 'Give your fingerprint or PIN code to turn this on.', 403) if mode else (200, now))
        if mode == '': LOCK.update(device=None, bound=False)
        else: LOCK['device']['mode'] = mode
        return 200, _lock_state()
    return 404, {}
def _pk_text(b): return _pk_b64.urlsafe_b64encode(b).rstrip(b'=').decode()
def _pk_bytes(t): return _pk_b64.urlsafe_b64decode(str(t) + '=' * (-len(str(t)) % 4))
def _pk_no(error, message, code): return code, {'error': error, 'message': message}
def _pk_begin(kind, origin):
    handle, challenge = _pk_secrets.token_urlsafe(12), _pk_text(_pk_secrets.token_bytes(32))
    PASSKEYS['challenges'][handle] = (kind, challenge, origin)
    return handle, challenge
def _pk_answer_ok(body, kind, origin):
    kept = PASSKEYS['challenges'].pop(str(body.get('handle') or ''), None)
    try: client = json.loads(_pk_bytes(body['credential']['response']['clientDataJSON']))
    except Exception: return False
    return bool(kept) and kept[0] == kind and client.get('challenge') == kept[1] and client.get('origin') == origin \
        and client.get('type') == ('webauthn.create' if kind == 'register' else 'webauthn.get')
def passkeys_api(method, p, body, origin):
    """(code, answer) for a /auth/passkeys path, or None when passkeys are off here (the caller's usual answer)."""
    if p == '/auth/passkeys/status': return 200, {'enabled': PASSKEYS['on'], 'origins': PASSKEYS.get('origins') or ([origin] if PASSKEYS['on'] else [])}
    if not PASSKEYS['on']: return (200, {'enabled': False, 'passkeys': [], 'password_recent': False, 'max': 10}) if p == '/auth/passkeys' and method == 'GET' else _pk_no('passkeys_off', 'Fingerprint sign-in is not switched on for this Logos.', 404)
    rp = urllib.parse.urlsplit(origin).hostname or 'localhost'
    if p == '/auth/passkeys/login/begin':
        handle, challenge = _pk_begin('login', origin)
        return 200, {'handle': handle, 'publicKey': {'challenge': challenge, 'rpId': rp, 'timeout': 300000, 'userVerification': 'required', 'allowCredentials': []}}
    if p == '/auth/passkeys/login/finish':
        if not _pk_answer_ok(body, 'login', origin): return _pk_no('challenge_unusable', 'That took too long, or was already used. Try again.', 400)
        row = next((x for x in PASSKEYS['list'] if x['credential_id'] == body['credential'].get('id')), None)
        if not row: return _pk_no('passkey_unknown', "This device's fingerprint sign-in is not on an account here any more. Sign in with your password; you can add it again in Settings › Sign-in.", 401)
        row['last_used_at'] = int(_time.time()); PASSKEYS.update(signed_out=False, recent=False)
        d = LOCK['device']; LOCK.update(bound=bool(d and d['method'] == 'finger' and d['passkey'] == row['id']), locked=False, fails=0)   # a new session, started with this passkey
        return 200, {'user': {'username': 'gary'}, 'setup_required': False}
    if PASSKEYS['signed_out']: return _pk_no('unauthenticated', 'Sign in again.', 403)
    public = lambda x: {k: x.get(k) for k in ('id', 'name', 'created_at', 'last_used_at')}
    if p == '/auth/passkeys' and method == 'GET':
        return 200, {'enabled': True, 'passkeys': [public(x) for x in PASSKEYS['list']], 'password_recent': PASSKEYS['recent'], 'max': 10, 'suggested_name': 'Android phone',
                     'origins': PASSKEYS.get('origins') or [origin]}
    if p == '/auth/passkeys/password':
        if body.get('password') != PK_PASSWORD: return _pk_no('invalid_password', 'That is not your password.', 403)
        PASSKEYS['recent'] = True; return 200, {'ok': True, 'seconds': 300}
    if p == '/auth/passkeys/register/begin':
        if body.get('password'):
            if body['password'] != PK_PASSWORD: return _pk_no('invalid_password', 'That is not your password.', 403)
            PASSKEYS['recent'] = True
        if not PASSKEYS['recent']: return _pk_no('password_needed', 'Type your password first.', 403)
        handle, challenge = _pk_begin('register', origin)
        return 200, {'handle': handle, 'publicKey': {'rp': {'name': 'Logos', 'id': rp}, 'user': {'id': _pk_text(b'usr_gary'), 'name': 'gary', 'displayName': 'Gary'},
            'challenge': challenge, 'pubKeyCredParams': [{'type': 'public-key', 'alg': -7}, {'type': 'public-key', 'alg': -257}], 'timeout': 300000,
            'excludeCredentials': [{'type': 'public-key', 'id': x['credential_id']} for x in PASSKEYS['list']],
            'authenticatorSelection': {'authenticatorAttachment': 'platform', 'residentKey': 'required', 'requireResidentKey': True, 'userVerification': 'required'}, 'attestation': 'none'}}
    if p == '/auth/passkeys/register/finish':
        if not _pk_answer_ok(body, 'register', origin): return _pk_no('challenge_unusable', 'That took too long, or was already used. Try again.', 400)
        if not PASSKEYS['recent']: return _pk_no('password_needed', 'Type your password first.', 403)
        PASSKEYS['n'] += 1
        row = {'id': f"pk_{PASSKEYS['n']}", 'name': ' '.join(str(body.get('name') or 'Android phone').split())[:40], 'created_at': int(_time.time()), 'last_used_at': None,
               'credential_id': body['credential'].get('id')}
        PASSKEYS['list'].append(row); return 200, {'passkey': public(row)}
    row = next((x for x in PASSKEYS['list'] if p == f"/auth/passkeys/{x['id']}"), None)
    if not row: return _pk_no('not_found', 'That one is not there any more.', 404)
    if method == 'PATCH':
        name = ' '.join(str(body.get('name') or '').split())[:40]
        if not name: return _pk_no('name_needed', 'Give it a name.', 400)
        row['name'] = name; return 200, {'passkey': public(row)}
    if method == 'DELETE':
        PASSKEYS['list'].remove(row)
        if (LOCK['device'] or {}).get('passkey') == row['id']: LOCK.update(device=None, bound=False)
        return 200, {'ok': True, 'left': len(PASSKEYS['list'])}
    return 404, {}

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    # The household agent renamed (4 Dec, checks/household_agent_name.mjs): a check sets the cookie fake_hh_name=Nova and
    # every answer names it so, as the real server does once the registry has the new display name.
    def hh_name(self):
        m = re.search(r'(?:^|;\s*)fake_hh_name=([^;]+)', self.headers.get('Cookie') or '')
        return urllib.parse.unquote(m.group(1)) if m else ''
    def _und_hid(self):
        q = dict(x.split('=', 1) for x in (self.path.split('?', 1)[1].split('&') if '?' in self.path else []) if '=' in x)
        return q.get('household', '')

    def send(self, code, body, ctype):
        if self.hh_name() and ctype == 'application/json' and isinstance(body, bytes):
            body = body.replace(b'Household agent', self.hh_name().encode())
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        _fresh()
        FAKE['/api/v2/home']['today'] = _home_today()
        p = self.path.split('?')[0]
        if p == '/__charts':          # 13 Dec: the chart module's own harness page (checks/charts.mjs); ?look=&theme=
            return self.send(200, open(os.path.join(HERE, 'charts_harness.html'), 'rb').read(), 'text/html')
        if p == '/api/v2/models/series':
            return self.send(200, json.dumps(series_fake(self.path.partition('?')[2])).encode(), 'application/json')
        if p == '/api/v2/models/pc':
            code, out = model_pc_api('GET', p, {}); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/api/v2/models/pc/here':    # the computer Logos is on: not read here (checks/setup_model_here.mjs gives its own)
            return self.send(200, json.dumps({'known': False}).encode(), 'application/json')
        if p == '/api/v2/models/pc/find':
            if MODEL_PC['v'] is None: MODEL_PC['v'] = _model_pc()
            code, out = model_find_api(self.path.partition('?')[2], _pc_derive(MODEL_PC['v'])); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__model_pc':
            return self.send(200, json.dumps(MODEL_PC['asked']).encode(), 'application/json')
        if p == '/api/v2/models/testing-ground':
            code, out = testing_ground_api('GET', p, {}); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__testing_ground':
            return self.send(200, json.dumps(TG['asked']).encode(), 'application/json')
        if p == '/api/v2/models/agents-model':
            code, out = agents_model_api('GET', {}); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__agents_model':
            return self.send(200, json.dumps(AM['asked']).encode(), 'application/json')
        if p == '/api/v2/models/profiles':
            code, out = model_fixes_api('GET', p, {}); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__model_fixes':
            return self.send(200, json.dumps(MF['asked']).encode(), 'application/json')
        if p == '/api/v2/models/improvement':
            code, out = improvement_api('GET', {}); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__model_improvement':
            return self.send(200, json.dumps(MI['asked']).encode(), 'application/json')
        if p.startswith('/api/v2/models/testing-ground/results/'):
            return self.send(200, json.dumps({'model': 'example/model-a', 'runs': 1}).encode(), 'application/json')
        if p in ('/', '/calendar'):
            html = open(os.path.join(REPO, 'gateway/html/app.html')).read()
            sys.path.insert(0, REPO) if REPO not in sys.path else None
            from gateway.calendar_app import calendar_entry_html, calendar_host_entry_html, on_calendar_host
            # The Calendar app's own host (checks/calendar_host.mjs asks for calendar.example.org): "/" is that app.
            if on_calendar_host(self.headers.get('Host', ''), CAL_HOST_ENV): html = calendar_host_entry_html(html)
            elif p == '/calendar': html = calendar_entry_html(html)        # the Calendar app's entry, as the real server makes it
            html = html.replace('<head>', '<head><script type="importmap">{"imports": {"/ui/mx.js": "/ui/__fake-mx.js", "@matrix-org/matrix-sdk-crypto-wasm": "/ui/vendor/matrix/crypto/index.mjs"}}</script>', 1)
            return self.send(200, html.encode(), 'text/html')
        if p == '/sw.js': return self.send(200, open(os.path.join(UI, 'sw.js'), 'rb').read(), 'text/javascript')
        if p == '/auth/lock':
            code, out = lock_api('GET', p, {}, self.pk_origin()); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.locked_out(p): return
        if p.startswith('/auth/passkeys'):
            code, out = passkeys_api('GET', p, {}, self.pk_origin()); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/auth/me' and PASSKEYS['on']:            # with passkeys on, this stand-in also knows signed in from signed out
            return self.send(401 if PASSKEYS['signed_out'] else 200, b'{}', 'application/json')
        if p == '/api/v2/me' and PASSKEYS['on']:
            return self.send(200, json.dumps({**FAKE[p], 'passkeys': True}).encode(), 'application/json')
        if p == "/ui/__fake-mx.js": return self.send(200, open(os.path.join(HERE, 'fake-mx.js'), 'rb').read(), 'text/javascript')
        # A check slows the API by leaving a file named slow here or in $OUT (run.sh's screenshot folder).
        if p.startswith('/api/') and any(os.path.exists(os.path.join(d, 'slow')) for d in (HERE, os.environ.get('OUT', HERE))): import time as _t; _t.sleep(1.2)
        # ...or only the calendar, as slow as the real one was on 28 Nov (1.6 s a range): a file named slow-calendar.
        if p == '/api/v2/calendar' and any(os.path.exists(os.path.join(d, 'slow-calendar')) for d in (HERE, os.environ.get('OUT', HERE))): import time as _t; _t.sleep(1.6)
        if p == '/__shopify':
            if 'reset=1' in self.path: SHOPIFY.update(saved=False, api_key='', profile='', state='none', posts=[])
            return self.send(200, json.dumps(SHOPIFY).encode(), 'application/json')
        if p == '/api/v2/shopify': return self.send(200, json.dumps({k: v for k, v in SHOPIFY.items() if k not in ('posts', 'next', 'test')}).encode(), 'application/json')
        if p == '/__panels': return self.send(200, json.dumps(panels_control({})).encode(), 'application/json')
        if p.startswith('/api/v2/panels'):
            code, out = panels_api('GET', p, self.path.partition('?')[2], {}); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__shop_open': return self.send(200, json.dumps(SHOP_OPEN[-1] if SHOP_OPEN else {}).encode(), 'application/json')
        if p.startswith('/api/v2/shop/offers/'):      # 12 Dec (gateway/shop_api.py): the Buy card's record of an offer
            m = re.fullmatch(r'/api/v2/shop/offers/(of_([a-f2-3])\2{23})(/detail|/img/(\d))?', p)
            if not m: return self.send(404, b'{"error":"not_found"}', 'application/json')
            oid, kind = m.group(1), m.group(2)
            base = {'name': 'Example Kettle 1.7 l', 'variant': '', 'shop': 'Example Goods', 'price': '£24.99', 'price_minor': 2499, 'currency': 'GBP',
                    'delivery': 'Delivery £3.95 · by Fri 18 Dec', 'warning': '', 'available': True, 'stale': False, 'checked': '14:05',
                    'link': 'checkout', 'held': '', 'buy': True, 'thumb': True, 'image': 0, 'rating': '4.8 ★ (40)', 'list_price': '£29.99',
                    'choices': '2 colours', 'running_low': False}
            fakes = {'a': base, 'b': {**base, 'available': False, 'buy': False}, 'c': {**base, 'held': 'Over this month’s budget.', 'buy': False},
                     'd': {**base, 'stale': True, 'warning': 'Ships in 3 weeks'}, 'e': {**base, 'name': 'Example Kettle 1.7 l Stainless Steel Cordless Rapid Boil Jug with Temperature Control and Keep Warm Function - Brushed Silver - Large', 'link': 'shop_page', 'delivery': 'Delivery shown at checkout',
                     'variant': 'Steel, extra long name to see how a long line wraps on a phone', 'thumb': False, 'rating': '', 'list_price': '', 'choices': ''},
                     'f': {'expired': True},
                     # 13 Dec: two more cards for next/previous in one message; the variant is the name again (as the shop sends it), sizes
                     '2': {**base, 'name': 'Example Teapot 0.9 l', 'variant': 'example teapot 0.9 L', 'price': '£18.00', 'list_price': '', 'choices': '13 sizes', 'rating': ''},
                     '3': {**base, 'name': 'Example Mug Set of 4', 'price': '£12.50', 'list_price': '', 'choices': '', 'rating': '4.2 ★ (9)'}}
            if m.group(3) is None: return self.send(200, json.dumps(fakes[kind]).encode(), 'application/json')
            if kind == 'f': return self.send(404, b'{"error":"not_found"}', 'application/json')
            if m.group(3) == '/detail':
                c = fakes[kind]
                var = {'key': '111', 'label': 'Cream', 'price': c['price'], 'list_price': c['list_price'], 'available': c['available'], 'running_low': kind == 'd',
                       'delivery': c['delivery'], 'image': 0, 'buy': c['buy'], 'link': c['link'], 'stale': c['stale'], 'checked': c['checked']}
                return self.send(200, json.dumps({
                    'name': c['name'], 'shop': c['shop'], 'held': c['held'], 'page': True, 'variant': var,
                    'policies': ['refund_policy', 'shipping_policy'] if kind in 'a23' else [],
                    'images': [{'src': f'/api/v2/shop/offers/{oid}/img/{i}', 'alt': f'Example Kettle view {i + 1}'} for i in range(5 if kind == 'a' else 1 if kind == '3' else 3)],
                    'description': 'A quiet kettle that boils fast.\n\n<img src=x onerror=alert(1)> Stainless steel inside.',
                    'features': ['1.7 litre capacity', 'Auto shut-off', 'Removable filter'],
                    'rating': {'value': 4.8, 'count': 40, 'scale_max': 5},
                    'options': [{'name': 'Colour', 'values': [{'label': 'Cream', 'available': True}, {'label': 'Matte Black', 'available': True},
                                                              {'label': 'Red', 'available': False}]}],
                    'warnings': ['Ships from abroad']}).encode(), 'application/json')
            return self.send(200, _tiny_png(int(m.group(4))), 'image/png')
        if p == '/api/v2/speaker/sample': return self.send(200, SAMPLE, 'audio/wav')
        if p == '/api/v2/speaker/tests/test-mode':
            return self.send(200, json.dumps(speaker_listen_state('rows=0' not in self.path)).encode(), 'application/json')
        if p == '/api/v2/speaker/tests/clips':
            return self.send(200, json.dumps({'clips': SPEAKER_LISTEN['clips'], 'problem': ''}).encode(), 'application/json')
        if re.fullmatch(r'/api/v2/speaker/tests/clips/([ws]|r-\d{8})-\d{6}-\d{3}/audio', p):
            return self.send(200, SAMPLE, 'audio/wav')
        if p == '/api/v2/house/switches': return self.send(200, json.dumps(switches_state()).encode(), 'application/json')
        if p == '/invite': return self.send(200, open(os.path.join(REPO, 'gateway/html/invite.html'), 'rb').read(), 'text/html')
        if p == '/reset': return self.send(200, open(os.path.join(REPO, 'gateway/html/reset.html'), 'rb').read(), 'text/html')
        if p == '/login':
            sys.path.insert(0, REPO) if REPO not in sys.path else None
            from gateway.calendar_app import calendar_host_login_html, on_calendar_host
            html = open(os.path.join(REPO, 'gateway/html/login.html')).read()
            return self.send(200, (calendar_host_login_html(html) if on_calendar_host(self.headers.get('Host', ''), CAL_HOST_ENV) else html).encode(), 'text/html')
        if p == '/setup': return self.send(200, open(os.path.join(REPO, 'gateway/html/setup.html'), 'rb').read(), 'text/html')
        if p == '/calendar/login': return self.send(200, open(os.path.join(REPO, 'gateway/html/login.html'), 'rb').read(), 'text/html')
        if p in ('/__spotify', '/api/v2/spotify', '/api/v2/widgets/music'):
            code, out = spotify_api('GET', p, {}); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__exports': return self.send(200, json.dumps({'posted': EXPORTS['posted'], 'deleted': EXPORTS['deleted']}).encode(), 'application/json')
        if re.fullmatch(r'/api/v2/people/[a-z-]+/imports', p):      # 10 Dec (agent_import_api.py): whoever has an agent to export can bring a file in
            who = p.split('/')[4]; can = who in EXPORTS and who not in ('posted', 'deleted')
            return self.send(200, json.dumps({'username': who, 'can': can, 'why_not': None if can else 'They have no agent of their own here.', 'keep_days': 30, 'max_bytes': 10 ** 11, 'upload': None, 'job': None, 'copies': IMPORT_COPIES.get(who, [])}).encode(), 'application/json')
        if re.fullmatch(r'/api/v2/people/[a-z-]+/exports(/.*)?', p):
            code, out = exports_api('GET', p, {}) or (404, {'error': 'not_found'})
            if isinstance(out, bytes):
                self.send_response(200); self.send_header('Content-Type', 'application/octet-stream'); self.send_header('Content-Length', str(len(out)))
                self.send_header('Content-Disposition', 'attachment; filename="ann-agent-2026-12-07.logos-agent"'); self.end_headers(); self.wfile.write(out); return
            return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/api/v2/households/household/rules':
            if 'reset=1' in self.path: HOUSE_RULES.update(text='', pending=False)
            return self.send(200, json.dumps(house_rules()).encode(), 'application/json')
        if p == '/api/v2/people':
            # Who may use which agent, as the server says it: each their own, both the household's.
            _pp = EXTRA.get(p, {'people': [], 'agents': []})
            _pp = {**_pp, 'people': [{**q, 'agents': q.get('agents') or {'household': True, q['username']: True}} for q in _pp.get('people', [])],
                   'agents': _pp.get('agents') or [{'name': 'bela', 'display_name': 'Béla’s agent', 'state': 'stopped'}, {'name': 'gary', 'display_name': 'Gary’s agent', 'state': 'running'}, {'name': 'household', 'display_name': 'Household agent', 'state': 'running'}]}
            return self.send(200, json.dumps({**_pp, **PEOPLE_ADMIN}).encode(), 'application/json')
        if p in PEOPLE: return self.send(200, json.dumps(PEOPLE[p]).encode(), 'application/json')
        if p.startswith('/api/v2/skills') and skills_fake(p, self.path) is not None: return self.send(200, json.dumps(skills_fake(p, self.path)).encode(), 'application/json')
        if p == '/api/v2/me/chat-account':
            CHAT_ACCOUNT['asked'] += 1
            none = re.search(r'(?:^|;\s*)fake_chat_account=none', self.headers.get('Cookie') or '') and not CHAT_ACCOUNT['made']
            return self.send(200, json.dumps({'matrix_id': '@gary:test', 'exists': not none}).encode(), 'application/json')
        if p == '/__chat_account':
            if 'reset=1' in self.path: CHAT_ACCOUNT.update(made=[], asked=0)
            return self.send(200, json.dumps(CHAT_ACCOUNT).encode(), 'application/json')
        # The names every screen gets without the People screen (people_api.handle_names, 4 Dec).
        if p == '/api/v2/me/people': return self.send(200, json.dumps({'people': [{k: q.get(k) for k in ('username', 'display_name', 'is_you')}
            for q in EXTRA.get('/api/v2/people', {}).get('people', [])]}).encode(), 'application/json')
        if p == '/api/v2/calendar/types':
            if 'reset=1' in self.path: TYPES.clear(); TYPE_POSTS.clear()
            if 'posts=1' in self.path: return self.send(200, json.dumps(TYPE_POSTS).encode(), 'application/json')
            return self.send(200, json.dumps(types_out()).encode(), 'application/json')
        if p == '/api/v2/calendar':
            import urllib.parse as _u
            return self.send(200, json.dumps(calendar_range(_u.parse_qs(self.path.partition('?')[2]))).encode(), 'application/json')
        if p == '/api/v2/lists':
            global LISTS
            if 'reset=1' in self.path: LISTS = _lists_start()
            return self.send(200, json.dumps(LISTS).encode(), 'application/json')
        if p == '/__advisor_posts':
            if 'reset=1' in self.path: ADVISOR_POSTS.clear()
            return self.send(200, json.dumps(ADVISOR_POSTS).encode(), 'application/json')
        if p == '/__updates_posts': return self.send(200, json.dumps(UPDATES_POSTS).encode(), 'application/json')
        if p.startswith('/__timeline/'): TIMELINE_REQUESTS[0] = p.endswith('/requests'); return self.send(200, b'{}', 'application/json')
        if p.startswith('/__digest/'): DIGEST[0] = p.rsplit('/', 1)[1]; return self.send(200, b'{}', 'application/json')
        if p == '/api/v2/failure-digest':
            period = (re.search(r'[?&]period=(\w+)', self.path) or [None, 'yesterday'])[1]
            return self.send(200, json.dumps(_digest(period)).encode(), 'application/json')
        if p.startswith('/__updates/'): UPDATES_STATE[0] = p.rsplit('/', 1)[1]; UPDATES_POSTS.clear(); return self.send(200, b'{}', 'application/json')
        if p == '/api/v2/updates/back':
            to = (re.search(r'[?&]to=([0-9a-f]+)', self.path) or [None, ''])[1]
            out = BACK_PLANS.get(to) or {'refused': (_BACK.get(to) or {}).get('reason') or 'That is not an earlier version of what is running.'}
            return self.send(200, json.dumps(out).encode(), 'application/json')
        if p == '/api/v2/updates':
            d = _updates_now(UPDATES[UPDATES_STATE[0]])
            # as gateway/updates.with_counts: how many changes each update brought (the oldest: git could not say)
            _n = {('1111111aaaa', '2222222bbbb'): 3, ('0000000cccc', '1111111aaaa'): 1, ('2222222bbbb', '3333333cccc'): 12}
            for _r in [d.get('status')] + list(d.get('history') or []):
                if isinstance(_r, dict) and _r.get('before'): _r['changes'] = _n.get((_r['before'], _r.get('after')))
            if 'check=1' not in self.path: d.pop('plan', None)      # as the real one: the plan only when asked to check
            return self.send(200, json.dumps(d).encode(), 'application/json')
        if p == '/api/v2/speaker/private':
            if 'reset=1' in self.path: SPEAKER_PRIVATE.update(state='invited', on=True)
            return self.send(200, json.dumps(SPEAKER_PRIVATE).encode(), 'application/json')
        if p == '/api/v2/homelab/connectors':
            if 'reset=1' in self.path: CONNECTORS.clear(); CONNECTORS.update(_connectors())
            if 'unset=1' in self.path:
                CONNECTORS.update(jellyseerr={'set_up': False, 'problem': '', 'per_day': 10, 'recent': [], 'remove': 'Disconnect', 'setup': _hc_fields('jellyseerr', False)}, agents=[],
                                  docmost={'set_up': False, 'problem': 'The email and password are missing.', 'offered': [], 'remove': 'Stop offering spaces', 'setup': _hc_fields('docmost', False)})
            if 'asked=1' in self.path: return self.send(200, json.dumps(HC_ASKED).encode(), 'application/json')
            return self.send(200, json.dumps(CONNECTORS).encode(), 'application/json')
        if p == '/api/v2/backups/agents':
            m = re.search(r'[?&]set=(\w+)', self.path)
            if m: BACKUPS_AGENTS.clear(); BACKUPS_AGENTS.update(_backups_agents(m.group(1)))
            return self.send(200, json.dumps(BACKUPS_AGENTS).encode(), 'application/json')
        if p == '/api/v2/backups':
            m = re.search(r'[?&]set=(\w+)', self.path)
            if m:
                BACKUPS_NEXT[0] = 'failed' if m.group(1) == 'failnext' else 'done'
                BACKUPS.clear(); BACKUPS.update(_backups(m.group(1)))
            elif BACKUPS.get('running') and BACKUPS.get('asked'):       # a Back up now ends at the next ask but one
                a = BACKUPS['asked']
                a['polls'] = a.get('polls', 0) + 1
                if a['polls'] >= 2:
                    BACKUPS.update(running=False)
                    a['result'] = BACKUPS_NEXT[0]
                    if a['result'] == 'done': BACKUPS.update(state='ok', last_ok=_NOW, age_h=0.0, last_failed=None)
                    else: BACKUPS.update(state='failed', last_failed=_NOW)
            return self.send(200, json.dumps(BACKUPS).encode(), 'application/json')
        if p == '/api/v2/health':
            if 'reset=1' in self.path: HEALTH.update(running=False, wait_s=0, ran_at=_NOW - 3600, by='schedule'); HEALTH_RUNS.clear()
            elif HEALTH['running']: HEALTH.update(running=False, wait_s=55, ran_at=_NOW, by='app')   # the run ends at the next ask
            return self.send(200, json.dumps({**HEALTH, 'runs': len(HEALTH_RUNS)}).encode(), 'application/json')
        # Gary's brain (Brain phase 1, 4 Dec): a made-up nested brain answering as gateway/brain_api.py does
        if p == '/__brain_reset': BRAIN.reset(); return self.send(200, b'{}', 'application/json')
        if p.startswith('/api/v2/agents/gary/brain'):
            import urllib.parse as _u
            got = BRAIN.get(p, {k: v[0] for k, v in _u.parse_qs(self.path.partition('?')[2]).items()}, self.headers)
            if got:
                code, body, extra = got
                data = json.dumps(body).encode() if body is not None else b''
                self.send_response(code)
                for k, v in extra.items(): self.send_header(k, v)
                if body is not None: self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data))); self.end_headers()
                if data: self.wfile.write(data)
                return
        if p in EXTRA: return self.send(200, json.dumps(EXTRA[p]).encode(), 'application/json')
        if p == '/api/v2/permissions/restart':
            name = (re.search(r'[?&]agent=([\w-]+)', self.path) or [None, ''])[1]
            return self.send(200, json.dumps(perm_restart_get(name)).encode(), 'application/json')
        if p == '/api/v2/permissions':
            hid = (re.search(r'[?&]household=([\w-]+)', self.path) or [None, 'household'])[1]
            return self.send(200, json.dumps(perm_grid(hid)).encode(), 'application/json')
        if p.startswith('/api/v2/agents/household/files'):
            import urllib.parse as _u
            if p == '/api/v2/agents/household/files' and 'reset=1' in self.path:
                global VAULT
                VAULT = _vault_start()
            got = vault_get(p, {k: v[0] for k, v in _u.parse_qs(self.path.partition('?')[2]).items()})
            if got is not None: return self.send(200, json.dumps(got).encode(), 'application/json')
            if p.endswith('/content'): return self.send(200, b'%PDF-1.4 fake', 'application/pdf')
        m = re.match(r'^/api/v2/agents/(\w+)/figures$', p)          # the agent at a glance (7 Dec, gateway/agent_figures.py)
        if m:
            return self.send(200, json.dumps({'home_bytes': 1_340_000_000, 'vault_files': 214, 'vault_bytes': 812_000_000, 'brain_pages': 96,
                                              'brain_bytes': 4_200_000, 'routines': {'built_in': {'on': 2, 'off': 0}, 'timed': {'on': 3, 'off': 1},
                                                                                     'spoken': {'on': 2, 'off': 0}},
                                              'now': {'memory': 429_000_000, 'limit': 2_147_483_648, 'cpu': 0.007, 'cpus': 2.0},
                                              'restarts': {'all': 9, 'crashes': 2},
                                              'prompt': {'fixed': 50240, 'estimated': False, 'window_min': PROMPT_NEED['window_min']}}).encode(), 'application/json')
        m = re.match(r'^/api/v2/agents/(\w+)/timeline$', p)
        if m and m.group(1) in TIMELINES:
            q = dict(x.split('=', 1) for x in (self.path.split('?', 1)[1].split('&') if '?' in self.path else []) if '=' in x)
            days = max(1, min(30, int(q.get('days') or 3)))
            tl = _timeline(m.group(1), *TIMELINES[m.group(1)], days=days)
            if TIMELINE_REQUESTS[0] and m.group(1) == 'household':
                tl['runs'] = sorted(_request_rows() + tl['runs'], key=lambda r: -r['start'])
            return self.send(200, json.dumps(tl).encode(), 'application/json')
        if p == '/api/v2/me/visibility':                 # its words name the household agent (visibility_facts.named)
            v = FAKE[p]
            return self.send(200, json.dumps({**v, **_vf_facts.named(v['columns'], v['rows'], self.hh_name() or 'Household agent')}).encode(), 'application/json')
        if p == '/api/v2/households/household/room-levels':       # what Logos wants in the household's group (4 Dec)
            ROOM_LEVELS['asked'] += 1
            return self.send(200, json.dumps(ROOM_LEVELS_WANT).encode(), 'application/json')
        if p == '/__room_levels': return self.send(200, json.dumps(ROOM_LEVELS).encode(), 'application/json')
        if p == '/api/v2/routines': return self.send(200, json.dumps(routines_home()).encode(), 'application/json')
        if p == '/api/v2/understood':
            return self.send(200, json.dumps(understood_view(self._und_hid())).encode(), 'application/json')
        if p == '/__understood/asked': return self.send(200, json.dumps(UNDERSTOOD['asked']).encode(), 'application/json')
        if re.match(r'^/api/v2/agents/gary/jobs/[0-9a-f]+$', p):
            code, out = job_detail(p.rsplit('/', 1)[1]); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__job_edits': return self.send(200, json.dumps(JOB_EDITS).encode(), 'application/json')
        if p == '/api/v2/agents/gary/job-places': return self.send(200, json.dumps(JOB_PLACES).encode(), 'application/json')
        if p == '/api/v2/agents/household/job-places':
            return self.send(200, json.dumps({'can': False, 'editable': True, 'jobs': {'h1': {'place': 'main', 'thread': None, 'title': ''}}, 'conversations': []}).encode(), 'application/json')
        if p == '/api/v2/agents' and 'fake_hh_plain=1' in (self.headers.get('Cookie') or ''):      # the household agent's room as any other group
            v = json.loads(json.dumps(FAKE[p])); [a.pop('household_name', None) for a in v['agents']]
            return self.send(200, json.dumps(v).encode(), 'application/json')
        if p in FAKE: return self.send(200, json.dumps(FAKE[p]).encode(), 'application/json')
        if p.startswith('/api/'): return self.send(200, b'{}', 'application/json')
        base, rest = (UI, p[4:]) if p.startswith('/ui/') else (ASSETS, p[8:]) if p.startswith('/static/') else (None, None)
        f = os.path.join(base, rest) if base else None
        if f and os.path.isfile(f):
            ct = 'text/javascript' if f.endswith(('.js', '.mjs')) else (mimetypes.guess_type(f)[0] or 'application/octet-stream')
            return self.send(200, open(f, 'rb').read(), ct)
        self.send(404, b'', 'text/plain')
    def do_POST(self):
        if more_change(self, 'POST'): return
        _m = re.fullmatch(r'/api/v2/homelab/connectors/([a-z]+)(/test)?', self.path.split('?')[0])
        if _m:      # Settings › Home connectors: save a connector's set-up, or test it
            _b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            code, out = connectors_setup('POST', _m.group(1), _b, bool(_m.group(2))); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path.split('?')[0] == '/api/v2/households/household/room-levels/applied':
            n = int(self.headers.get('Content-Length') or 0); ROOM_LEVELS['applied'].append(json.loads(self.rfile.read(n) or b'{}'))
            return self.send(200, b'{"ok": true}', 'application/json')
        if self.path == '/__room_want':          # the household's chat as Logos wants it: name, members, complete
            n = int(self.headers.get('Content-Length') or 0); ROOM_LEVELS_WANT['want'].update(json.loads(self.rfile.read(n) or b'{}'))
            return self.send(200, b'{}', 'application/json')
        if self.path == '/__room_levels_reset':
            for k in ('name', 'members', 'complete'): ROOM_LEVELS_WANT['want'].pop(k, None)
            ROOM_LEVELS.update(asked=0, applied=[]); return self.send(200, b'{}', 'application/json')
        p = self.path.split('?')[0]
        n = int(self.headers.get('Content-Length') or 0); body = json.loads(self.rfile.read(n) or b'{}') if n else {}
        if p == '/__panels': return self.send(200, json.dumps(panels_control(body)).encode(), 'application/json')
        if p.startswith('/api/v2/panels'):
            code, out = panels_api('POST', p, '', body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/api/v2/shopify/test':
            SHOPIFY['posts'].append({'test': True, **{k: ('<secret>' if k == 'client_secret' and v else v) for k, v in body.items()}})
            return self.send(200, json.dumps({'state': 'connected', 'message': SHOPIFY['test']}).encode(), 'application/json')
        if re.fullmatch(r'/api/v2/shop/offers/of_([a-f2-3])\1{23}/open', p):   # 12 Dec: the Buy button asks for the shop's address
            SHOP_OPEN.append(body)
            if p[len('/api/v2/shop/offers/of_')] == 'd': return self.send(429, json.dumps({'error': 'The shop is busy. Try again in a few minutes.'}).encode(), 'application/json')
            if str(body.get('to', '')).startswith('policy:'): return self.send(200, json.dumps({'url': 'https://example-goods.test/policies/' + body['to'][7:]}).encode(), 'application/json')
            if body.get('to') == 'page': return self.send(200, json.dumps({'url': 'https://example-goods.test/products/kettle?variant=' + str(body.get('variant', ''))}).encode(), 'application/json')
            return self.send(200, json.dumps({'url': 'https://example-goods.test/checkouts/c/1?key=k'}).encode(), 'application/json')
        if re.fullmatch(r'/api/v2/shop/offers/of_([a-f2-3])\1{23}/choose', p):   # 13 Dec: a colour picked in the sheet
            sel = {x.get('label') for x in body.get('selected', [])}
            if 'Red' in sel: return self.send(400, json.dumps({'error': 'That choice is not available.'}).encode(), 'application/json')
            black = 'Matte Black' in sel
            return self.send(200, json.dumps({'variant': {'key': '222' if black else '111', 'label': 'Matte Black' if black else 'Cream', 'price': '£27.50' if black else '£24.99',
                'list_price': '', 'available': True, 'running_low': black, 'delivery': 'Delivery £4.95 · by Mon 21 Dec' if black else 'Delivery £3.95 · by Fri 18 Dec',
                'image': 1 if black else 0, 'buy': True, 'link': 'checkout', 'stale': False, 'checked': '14:06'}}).encode(), 'application/json')
        if p == '/api/v2/me/chat-account':
            if body.get('password') == 'wrong': return self.send(403, json.dumps({'error': 'wrong_password', 'message': 'That is not your Logos password.'}).encode(), 'application/json')
            CHAT_ACCOUNT['made'].append({'pw': body.get('password')})
            return self.send(201, json.dumps({'matrix_id': '@gary:test', 'exists': True}).encode(), 'application/json')
        if p == '/__job_edits': TEST_RUNS.clear(); JOB_EDITS.clear(); JOB_PLACES.clear(); JOB_PLACES.update(_job_places()); return self.send(200, b'{}', 'application/json')
        if p == '/api/v2/models/queue/stop':                   # 8 Dec: Stop on a running or waiting request
            q = FAKE['/api/v2/models/queue']; QUEUE_STOPPED.append(body.get('id'))
            for k in ('running', 'waiting'): q[k] = [r for r in q[k] if r.get('id') != body.get('id')]
            return self.send(200, json.dumps({'stopped': True, **q}).encode(), 'application/json')
        if p == '/__status':                                    # 13 Dec: {down: ['Voice'], server_off: true} marks those down; {} puts all up (Models: the down row, Live's Services)
            st = FAKE['/api/v2/models']['status']; names = body.get('down') or []
            for x in st['services']: x['up'] = x['name'] not in names
            st['model_server']['up'] = not body.get('server_off')
            return self.send(200, b'{}', 'application/json')
        if p == '/__queue':                                     # what was stopped; {reset: true} puts the queue back
            if body.get('reset'): FAKE['/api/v2/models/queue'] = json.loads(_QUEUE_START); QUEUE_STOPPED.clear()
            if isinstance(body.get('set'), dict): FAKE['/api/v2/models/queue'].update(body['set'])      # e.g. what waits for the AI computer
            return self.send(200, json.dumps({'stopped': list(QUEUE_STOPPED)}).encode(), 'application/json')
        if p in ('/__spotify', '/api/v2/spotify/connect', '/api/v2/spotify/control'):
            code, out = spotify_api('POST', p, body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/api/v2/notifications/read' and body.get('all') is True:     # Mark all read (8 Dec): everything up to now
            import time as _t
            FAKE['/api/v2/notifications']['seen_until'] = _t.time(); FAKE['/api/v2/notifications']['read_ids'] = []
            return self.send(200, json.dumps({'seen_until': FAKE['/api/v2/notifications']['seen_until'], 'read_ids': []}).encode(), 'application/json')
        if p == '/api/v2/speaker/tests/test-mode':             # 13 Dec: wake word test mode
            if SPEAKER_LISTEN['mode'] == 'unset': return self.send(409, b'{"error": "not_set_up", "message": "The speaker\'s wake words are not set up."}', 'application/json')
            on = body.get('on') is True
            SPEAKER_LISTEN.update(mode='on' if on else 'off', until=datetime.datetime.now().timestamp() + 1800 if on else 0)
            return self.send(200, json.dumps(speaker_listen_state()).encode(), 'application/json')
        if p == '/__speaker_listen':
            SPEAKER_LISTEN.clear(); SPEAKER_LISTEN.update(_speaker_listen_fake(body.get('mode', 'off'))); return self.send(200, b'{}', 'application/json')
        if p == '/api/v2/speaker/tests/clips/delete':          # Settings › Speaker › Tests (7 Dec)
            SPEAKER_LISTEN['clips'] = []
            SPEAKER_TESTS['clips'] = 0; [r.update(kept=0) for r in SPEAKER_TESTS['switches'] if 'kept' in r]; return self.send(200, json.dumps(SPEAKER_TESTS).encode(), 'application/json')
        if p == '/__speaker_tests':
            SPEAKER_LISTEN.clear(); SPEAKER_LISTEN.update(_speaker_listen_fake())
            SPEAKER_TESTS.clear(); SPEAKER_TESTS.update(_speaker_tests_fake()); return self.send(200, b'{}', 'application/json')
        if p == '/__understood':
            UNDERSTOOD.update(wordings=_understood_seed(), many=False, rivers=[], asked=[]); return self.send(200, b'{}', 'application/json')
        if p == '/__understood/many': UNDERSTOOD['many'] = True; return self.send(200, b'{}', 'application/json')
        if p.startswith('/api/v2/understood/'):
            code, out = understood_api('POST', p, body, self._und_hid()); return self.send(code, json.dumps(out).encode(), 'application/json')
        m = re.match(r'^/api/v2/agents/gary/jobs/([0-9a-f]+)/place$', p)
        if m:
            JOB_EDITS.append({'job': m.group(1), 'action': 'place', **body})
            code, out = job_place(m.group(1), body); return self.send(code, json.dumps(out).encode(), 'application/json')
        m = re.match(r'^/api/v2/agents/gary/routines/spoken/(a[0-9a-f]+)/run$', p)       # Test (13 Dec): a run kept as where "test"
        if m:
            code, out = routine_test(m.group(1)); return self.send(code, json.dumps(out).encode(), 'application/json')
        m = re.match(r'^/api/v2/agents/gary/jobs/([0-9a-f]+)/(edit|run|pause|resume|remove)$', p)
        if m:
            JOB_EDITS.append({'job': m.group(1), 'action': m.group(2), **body})
            if m.group(2) == 'edit' and body.get('prompt'): JOB_PROMPTS[m.group(1)] = body['prompt']
            return self.send(200, b'{"ok": true}', 'application/json')
        if p == '/__model_pc':
            MODEL_PC.update(v=_model_pc(), asked=[]); MODEL_PC['v'].update(body.get('set') or {}); return self.send(200, b'{}', 'application/json')
        if p.startswith('/api/v2/models/pc/'):
            code, out = model_pc_api('POST', p, body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__model_fixes':
            MF.update(v=_model_fixes(), asked=[], fail=bool(body.get('fail')))
            model_fixes_improvement(bool(body.get('improvement'))); return self.send(200, b'{}', 'application/json')
        if p.startswith('/api/v2/models/proposals/'):
            code, out = proposals_api(p, body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p.startswith('/api/v2/models/profiles/') and p.endswith('/reprove'):
            code, out = reprove_api(p); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__model_improvement':
            MI.update(v=_mi(), asked=[]); MI['v'].update(body.get('set') or {}); return self.send(200, b'{}', 'application/json')
        if p == '/__agents_model':
            AM.update(v=_agents_model(), asked=[]); AM['v'].update(body.get('set') or {}); return self.send(200, b'{}', 'application/json')
        if p == '/api/v2/models/agents-model':
            code, out = agents_model_api('POST', body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__testing_ground':
            TG.update(v=_testing_ground(), asked=[])
            st = body.get('set') or {}
            if st.pop('proposal', None): TG['v']['proposal'] = dict(TG_PROPOSAL)
            TG['v'].update(st); return self.send(200, b'{}', 'application/json')
        if p.startswith('/api/v2/models/testing-ground/proposal/') or p in ('/api/v2/models/testing-ground/tonight', '/api/v2/models/testing-ground/now', '/api/v2/models/testing-ground/stop'):
            code, out = testing_ground_api('POST', p, body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/__passkeys':
            if body.get('reset'): PASSKEYS.update(list=[], recent=False, signed_out=False, challenges={}, n=0, origins=None)
            if body.get('reset'): LOCK.update(device=None, bound=False, locked=False, pin='', fails=0, refused=0, seen=0, hidden=0)
            if isinstance(body.get('lock'), dict): LOCK.update({k: body['lock'][k] for k in ('locked', 'refused', 'seen', 'hidden', 'pin', 'fails') if k in body['lock']})
            PASSKEYS.update({k: body[k] for k in ('on', 'recent', 'signed_out', 'origins') if k in body})
            return self.send(200, json.dumps({k: PASSKEYS[k] for k in ('on', 'recent', 'signed_out')} | {'passkeys': [x['name'] for x in PASSKEYS['list']], 'lock': {**{k: LOCK[k] for k in ('refused', 'seen', 'hidden', 'fails', 'bound')}, **_lock_state()}}).encode(), 'application/json')
        if p.startswith('/auth/lock'):
            code, out = lock_api('POST', p, body, self.pk_origin()); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.locked_out(p): return
        if p.startswith('/api/v2/agents/gary/brain/'):               # Brain phase 2 (5 Dec): new pages, "editing" notes
            got = BRAIN.post(p, body)
            if got: return self.send(got[0], json.dumps(got[1]).encode(), 'application/json')
        if p.startswith('/auth/passkeys'):
            code, out = passkeys_api('POST', p, body, self.pk_origin()); return self.send(code, json.dumps(out).encode(), 'application/json')
        if PASSKEYS['on'] and p in ('/auth/login', '/auth/logout', '/auth/refresh'):
            if p == '/auth/logout': PASSKEYS.update(signed_out=True, recent=False); return self.send(204, b'', 'application/json')
            if p == '/auth/refresh': return self.send(401 if PASSKEYS['signed_out'] else 200, b'{}', 'application/json')
            if body.get('password') != PK_PASSWORD: return self.send(401, b'{"error": "invalid_credentials"}', 'application/json')
            PASSKEYS.update(signed_out=False, recent=True); LOCK.update(bound=False, locked=False, fails=0)      # a new session, on no device yet
            return self.send(200, json.dumps({'user': {'username': 'gary'}, 'setup_required': False}).encode(), 'application/json')
        if p == '/auth/reset/check' and body.get('token') != 'GOODRESET': return self.send(410, json.dumps({'error': 'reset_unusable', 'message': 'This link cannot be used.'}).encode(), 'application/json')
        if p == '/auth/invite/check' and body.get('token') != 'GOODTOKEN': return self.send(410, json.dumps({'error': 'invite_unusable', 'message': 'This invitation link cannot be used.'}).encode(), 'application/json')
        if p.startswith('/api/v2/lists/'):
            code, out = lists_change(p.rsplit('/', 1)[1], body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p.startswith('/api/v2/calendar/types/'):
            code, out = types_change(p.rsplit('/', 1)[1], body); return self.send(code, json.dumps(out).encode(), 'application/json')
        got = vault_post(p)
        if got: return self.send(got[0], json.dumps(got[1]).encode(), 'application/json')
        if p == '/api/v2/advisor/local':
            ADVISOR_POSTS.append([p, body])
            return self.send(200, json.dumps({'answer': 'A yearly service is usually a fixed fee.', 'model': 'Model-A', 'seconds': 12.4}).encode(), 'application/json')
        if p == '/api/v2/advisor/ask':
            ADVISOR_POSTS.append([p, body])
            return self.send(200, json.dumps({'status': 'sending', 'id': 'own1', 'estimate_max_usd': 0.12}).encode(), 'application/json')
        if p.startswith('/api/v2/advisor-budget/'):
            ADVISOR_POSTS.append([p, body])
            return self.send(200, json.dumps({'change': f"raised by ${body.get('dollars')}"}).encode(), 'application/json')
        if p == '/api/v2/updates':
            UPDATES_POSTS.append(body)
            if body.get('to') and body['to'] not in BACK_PLANS:
                return self.send(409, json.dumps({'error': "Can't go back past a bigger change: a database change"}).encode(), 'application/json')
            UPDATES_STATE[0] = 'running'; return self.send(200, b'{"started": true}', 'application/json')
        if p == '/api/v2/speaker/private/chat':
            return self.send(200, json.dumps({'room': '!own:test', 'state': 'invited'}).encode(), 'application/json')
        if p == '/api/v2/backups/run':
            if BACKUPS.get('running'): return self.send(409, json.dumps({'error': 'running', 'message': 'A backup is running already.'}).encode(), 'application/json')
            if BACKUPS.get('wait_s'): return self.send(429, json.dumps({'error': 'too_soon', 'wait_s': BACKUPS['wait_s'], 'message': 'Started a moment ago: again in 10 min.'}).encode(), 'application/json')
            BACKUPS.update(running=True, wait_s=600, asked={'at': _NOW, 'result': 'running'})
            return self.send(202, b'{"started": true, "running": true}', 'application/json')
        if p == '/api/v2/health/run':
            if HEALTH['running'] or HEALTH['wait_s']: return self.send(429, json.dumps({'error': 'too_soon', 'message': 'Checked a moment ago.'}).encode(), 'application/json')
            HEALTH_RUNS.append(1); HEALTH['running'] = True
            return self.send(202, b'{"started": true, "running": true}', 'application/json')
        if re.fullmatch(r'/api/v2/people/[a-z-]+/exports', p):
            code, out = exports_api('POST', p, body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p in PEOPLE_POST: code, out = PEOPLE_POST[p]; return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/api/v2/people/ann/password-reset':          # 4 Dec: a one-time link to choose a new password
            PEOPLE['/api/v2/people/ann']['password_reset'] = {'expires_at': _NOW + 86400}
            return self.send(200, json.dumps({'username': 'ann', 'token': 'RESETTOKEN-not-a-secret', 'expires_at': _NOW + 86400}).encode(), 'application/json')
        if p == '/__perm_households':
            perm_households(body.get('households') or []); return self.send(200, b'{}', 'application/json')
        if p == '/api/v2/permissions/restart/cancel':
            code, out = perm_cancel(body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p in ('/api/v2/permissions/restart', '/api/v2/permissions/discard'):
            code, out = (perm_restart if p.endswith('/restart') else perm_discard)(body)
            return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path.endswith('/settings/apply'): HOUSE_RULES['pending'] = False
        if self.path.endswith('/settings/apply'):
            return self.send(202, json.dumps({'state': 'restarting', 'message': "Recreating Gary's agent: about a minute without replies.", 'seconds': 1, 'lines': []}).encode(), 'application/json')
        self.send(200, b'{}', 'application/json')
    def locked_out(self, p):
        """True (and 423 sent) for a path that carries someone's data while this session is locked."""
        if not (_is_locked() and (p.startswith('/api/') or p.startswith('/auth/passkeys/') or p in ('/auth/passkeys', '/auth/me'))): return False
        if p in ('/auth/passkeys/status', '/auth/passkeys/login/begin', '/auth/passkeys/login/finish'): return False
        LOCK['refused'] += 1
        self.send(423, json.dumps(_lock_refusal()[1]).encode(), 'application/json'); return True
    def pk_origin(self):
        return self.headers.get('Origin') or f"http://{self.headers.get('Host', 'localhost')}"
    def _pk_change(self, method):
        p = self.path.split('?')[0]
        n = int(self.headers.get('Content-Length') or 0); body = json.loads(self.rfile.read(n) or b'{}') if n else {}
        if p.startswith('/api/v2/panels'):
            code, out = panels_api(method, p, '', body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if method == 'DELETE' and re.fullmatch(r'/api/v2/people/[a-z-]+/exports/[0-9a-f]{16}', p):
            code, out = exports_api('DELETE', p, body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/api/v2/shopify' and method == 'DELETE':
            SHOPIFY.update(saved=False, api_key='', profile='', state='none')
            return self.send(200, json.dumps({k: v for k, v in SHOPIFY.items() if k not in ('posts', 'next', 'test')}).encode(), 'application/json')
        if method == 'DELETE' and p == '/api/v2/spotify':
            code, out = spotify_api('DELETE', p, body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if p == '/auth/lock/pin' and method == 'DELETE':
            code, out = lock_api('DELETE', p, body, self.pk_origin()); return self.send(code, json.dumps(out).encode(), 'application/json')
        m = re.fullmatch(r'/api/v2/homelab/spaces/([a-z-]+)/([A-Za-z0-9-]+)', p) if method == 'DELETE' else None
        if m:      # Settings › Home connectors: take a space away from an agent
            for a in CONNECTORS['agents']:
                if a['name'] == m.group(1) and any(s['id'] == m.group(2) for s in a['spaces']):
                    a['spaces'] = [s for s in a['spaces'] if s['id'] != m.group(2)]
                    return self.send(200, b'{"ok": true}', 'application/json')
            return self.send(404, b'{"error": "not_found"}', 'application/json')
        if method == 'DELETE' and re.fullmatch(r'/api/v2/speaker/tests/clips/([ws]|r-\d{8})-\d{6}-\d{3}', p):     # 13 Dec: one recording
            cid = p.rsplit('/', 1)[1]
            if not any(c['id'] == cid for c in SPEAKER_LISTEN['clips']): return self.send(404, b'{"error": "not_found", "message": "That recording is no longer kept."}', 'application/json')
            SPEAKER_LISTEN['clips'] = [c for c in SPEAKER_LISTEN['clips'] if c['id'] != cid]; SPEAKER_TESTS['clips'] = len(SPEAKER_LISTEN['clips'])
            return self.send(200, json.dumps({'clips': SPEAKER_LISTEN['clips'], 'problem': ''}).encode(), 'application/json')
        if method == 'DELETE' and p.startswith('/api/v2/understood/'):
            code, out = understood_api('DELETE', p, body, self._und_hid()); return self.send(code, json.dumps(out).encode(), 'application/json')
        if not p.startswith('/auth/passkeys/'): return self.send_error(501, 'Unsupported method')      # as before these two existed
        if self.locked_out(p): return
        code, out = passkeys_api(method, p, body, self.pk_origin()); return self.send(code, json.dumps(out).encode(), 'application/json')
    def do_PATCH(self): return self._pk_change('PATCH')
    def do_DELETE(self):
        if more_change(self, 'DELETE'): return
        _m = re.fullmatch(r'/api/v2/homelab/connectors/([a-z]+)', self.path.split('?')[0])
        if _m:
            code, out = connectors_setup('DELETE', _m.group(1), {}, False); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path.startswith('/api/v2/agents/gary/brain/page'):          # Brain tabs (13 Dec): delete a page
            import urllib.parse as _u
            code, out = BRAIN.delete(self.path.split('?')[0], {k: v[0] for k, v in _u.parse_qs(self.path.partition('?')[2]).items()})
            return self.send(code, json.dumps(out).encode(), 'application/json')
        return self._pk_change('DELETE')
    def do_PUT(self):
        if more_change(self, 'PUT'): return
        if self.path == '/api/v2/households/household/rules':
            _b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            if _b.get('version') != str(len(HOUSE_RULES['text'])): return self.send(400, b'{"message": "Someone else changed the house rules meanwhile."}', 'application/json')
            HOUSE_RULES.update(text=_b['text'].strip(), pending=True); return self.send(200, json.dumps(house_rules()).encode(), 'application/json')
        _m = re.fullmatch(r'/api/v2/homelab/connectors/([a-z]+)(/test)?', self.path.split('?')[0])
        if _m:      # Settings › Home connectors: save a connector's set-up, or test it
            _b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            code, out = connectors_setup('PUT', _m.group(1), _b, bool(_m.group(2))); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path.split('?')[0] == '/api/v2/permissions' and self.headers.get('X-Hc') != 'no':
            _raw = self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}'
            _b = json.loads(_raw)
            if _b.get('cell') == 'network.connectors' and 'changes' not in _b:      # Home connectors: an agent's Access
                HC_ASKED.append(['access', _b])
                for a in CONNECTORS['agents']:
                    if a['name'] == _b.get('agent'): a.update(level=_b.get('level'), lowered='' if _b.get('level') == a['top'] else _b.get('level'))
                return self.send(200, b'{"done": []}', 'application/json')
            import io as _io
            self.rfile = _io.BytesIO(_raw)                     # the Permissions page's own save: read again below
        if self.path.split('?')[0] == '/api/v2/backups/settings':     # 16 Dec: the time, the nights kept, the folder
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            BACKUPS.setdefault('puts', []).append(body)
            if 'folder' in body:
                f = (body.get('folder') or '').strip()
                if not f.startswith('/'): return self.send(400, json.dumps({'error': 'bad_folder', 'message': "Type the folder's full path, starting with /."}).encode(), 'application/json')
                if f == '/mnt/missing': return self.send(400, json.dumps({'error': 'bad_folder', 'message': 'That folder does not exist on the server.'}).encode(), 'application/json')
                if f.startswith('/home/') and not body.get('sure'):
                    return self.send(409, json.dumps({'error': 'same_disk', 'folder': f, 'message': 'That is on the disk Logos runs on: a disk failure loses Logos and its backup together.'}).encode(), 'application/json')
                BACKUPS.update(folder=f, where='same_disk' if f.startswith('/home/') else 'network', state='never', last_ok=None, age_h=None, bytes=None, files=None, copies=0)
            if 'time' in body: BACKUPS.update(time=body['time'], next_run=_NOW + 5 * 3600)
            if 'keep' in body: BACKUPS.update(keep=body['keep'])
            return self.send(200, json.dumps(BACKUPS).encode(), 'application/json')
        if self.path.split('?')[0] == '/api/v2/shopify':        # 12 Dec: Settings › Shopify; the secret is never answered
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            SHOPIFY['posts'].append({k: ('<secret>' if k == 'client_secret' and v else v) for k, v in body.items()})
            SHOPIFY.update(saved=True, api_key=body.get('api_key', ''), profile=body.get('profile', ''), state=SHOPIFY['next'])
            return self.send(200, json.dumps({k: v for k, v in SHOPIFY.items() if k not in ('posts', 'next', 'test')}).encode(), 'application/json')
        if self.path.split('?')[0] in ('/api/v2/spotify/app', '/api/v2/spotify/player'):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            code, out = spotify_api('PUT', self.path.split('?')[0], body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path.split('?')[0] == '/api/v2/models/improvement':
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            code, out = improvement_api('PUT', body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path.split('?')[0].startswith('/api/v2/models/profiles/'):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            code, out = model_fixes_api('PUT', self.path.split('?')[0], body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path.split('?')[0] == '/api/v2/models/testing-ground':
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            code, out = testing_ground_api('PUT', self.path, body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path.split('?')[0] == '/api/v2/models/pc':
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            code, out = model_pc_api('PUT', self.path, body); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path in ('/auth/lock', '/auth/lock/pin'):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            code, out = lock_api('PUT', self.path, body, self.pk_origin()); return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.locked_out(self.path.split('?')[0]): return
        if self.path in ('/api/v2/people/ann/role', '/api/v2/people/ann/household-admin'):     # 4 Dec
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            ann = PEOPLE['/api/v2/people/ann']
            if self.path.endswith('/role'):
                ann['role'] = body.get('role'); ann['is_admin'] = body.get('role') == 'admin'
                return self.send(200, json.dumps({'ok': True, 'username': 'ann', 'role': ann['role'], 'changed': True}).encode(), 'application/json')
            ann['household_admin'] = ['Household'] if body.get('on') else []
            ann['household']['admins'] = ['ann', 'bela'] if body.get('on') else ['bela']
            return self.send(200, json.dumps({'ok': True, 'username': 'ann', 'household': ann['household'], 'on': body.get('on')}).encode(), 'application/json')
        if self.path.startswith('/api/v2/agents/gary/brain/'):
            got = BRAIN.put(self.path.split('?')[0], json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}'))
            if got: return self.send(got[0], json.dumps(got[1]).encode(), 'application/json')
        if self.path == '/api/v2/speaker/tests':               # Settings › Speaker › Tests (7 Dec)
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            row = next((r for r in SPEAKER_TESTS['switches'] if r['id'] == body.get('id') and r['kind'] != 'info'), None)
            if row is None or not isinstance(body.get('on'), bool): return self.send(400, b'{"error": "bad_request"}', 'application/json')
            row['on'] = body['on']
            if row['kind'] == 'timed': row['until'] = (datetime.datetime.now().timestamp() + 7200) if body['on'] else 0
            return self.send(200, json.dumps(SPEAKER_TESTS).encode(), 'application/json')
        if self.path == '/api/v2/permissions':
            code, out = perm_put(json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}'))
            return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path == '/api/v2/house/switches':
            code, out = switches_put(json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}'))
            return self.send(code, json.dumps(out).encode(), 'application/json')
        if self.path == '/api/v2/speaker/button':
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            b = FAKE['/api/v2/speaker/button']
            for k in ('hold', 'double'):
                if k in body:
                    if body[k] not in [o['value'] for o in b['options'][k]]: return self.send(400, b'{"error": "bad_choice"}', 'application/json')
                    b[k] = body[k]
            return self.send(200, json.dumps(b).encode(), 'application/json')
        if self.path.endswith('/speaker-languages'):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            on = [l for l in ('en', 'fr') if l not in body.get('off', [])]
            if not on: return self.send(400, json.dumps({'error': 'one_needed', 'message': 'At least one language stays on.'}).encode(), 'application/json')
            return self.send(200, json.dumps({'languages': on}).encode(), 'application/json')
        if self.path.endswith('/settings'):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            out = json.loads(json.dumps(FAKE['/api/v2/agents/gary/settings']))
            if 'soul' in body: out['soul'].update(text=body['soul'], custom=True)
            if 'voice_echo' in body: out['chat']['voice_echo']['value'] = bool(body['voice_echo'])
            if 'subagents' in body and 'subagents' in out: out['subagents']['value'] = bool(body['subagents'])
            if 'web_confirm' in body and 'web_confirm' in out: out['web_confirm']['value'] = bool(body['web_confirm'])
            if 'speaker_think' in body:
                if body['speaker_think'] not in ('asked', 'always'):
                    return self.send(400, json.dumps({'error': 'invalid', 'message': 'Think before answering is Only when asked or Always.'}).encode(), 'application/json')
                out['chat']['speaker_think'] = {'value': body['speaker_think'], 'default': 'asked', 'locked': None}
            if 'display_name' in body: out['chat']['display_name']['value'] = out['display_name'] = body['display_name'].strip()
            if 'model' in body: out['model'].update(default=body['model']['default'], context_length=body['model']['context_length'])
            # As the gateway: a new name is used at once (nothing to restart for); the rest waits for a restart.
            pending = bool(set(body) - {'display_name', 'speaker_name', 'speaker_think', 'confirm'})   # speaker_think: read per turn
            return self.send(200, json.dumps({**out, 'pending': pending, 'changed': sorted(body), 'warnings': []}).encode(), 'application/json')
        self.send(200, b'{"routines": {}}', 'application/json')
# The household's group levels (gateway/household_room_power.desired): Gary and Béla its household admins.
ROOM_LEVELS_WANT = {'household': 'household', 'room_id': '!group:test', 'agent_id': '@household-agent:test',
                    'want': {'users': {'@gary:test': 50, '@bela:test': 50}, 'rules': {'admin_level': 50, 'at_most': {'kick': 50, 'invite': 50},
                             'kept_above': ['ban', 'redact', 'state_default'], 'events': 'raised', 'events_at': {'org.logos.agents_follow': 50},
                             'defaults': {'kick': 50, 'ban': 50, 'redact': 50, 'invite': 0, 'state_default': 50, 'events_default': 0, 'users_default': 0}}}}
ROOM_LEVELS = {'asked': 0, 'applied': []}
http.server.ThreadingHTTPServer(('127.0.0.1', int(sys.argv[2])), H).serve_forever()
