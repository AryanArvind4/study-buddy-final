import React, { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';
import { useCurrentUser } from '../hooks';
import { Alert, AppShell, ConfirmModal, Icon, PageHead, Segmented, Spinner, useToast } from './ui';

const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const DAY_LONG = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const PREFS_KEY = 'sb-shuttle';

export const ROUTES = {
  main: { label: 'Campus loop', up: 'To TSMC Building', down: 'To Main Gate' },
  nanda: { label: 'Nanda shuttle', up: 'To Nanda Campus', down: 'To Main Campus' },
};
const LINES = {
  red: 'Red line', green: 'Green line', route1: 'Route 1', route2: 'Route 2',
};
const BUSES = { large: 'Large bus', city83: 'City bus 83 · paid' };

const toMin = hhmm => {
  const [h, m] = hhmm.split(':').map(Number);
  return h * 60 + m;
};

/** The time and date in Taiwan, whatever the device's own time zone is. */
export function taipeiNow() {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', {
    timeZone: 'Asia/Taipei', weekday: 'short', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(new Date()).map(p => [p.type, p.value]));
  return {
    day: DAY_NAMES.indexOf(parts.weekday),
    min: Number(parts.hour) * 60 + Number(parts.minute),
    date: `${parts.year}-${parts.month}-${parts.day}`,
  };
}

function addDays(date, n) {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

const fmtDate = date => new Date(`${date}T00:00:00Z`)
  .toLocaleDateString(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' });

export function countdown(mins) {
  if (mins <= 0) return 'Leaving now';
  if (mins < 60) return `${mins} min`;
  return `${Math.floor(mins / 60)} h ${mins % 60} min`;
}

export function readPrefs() {
  try {
    const p = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}');
    return {
      route: ROUTES[p.route] ? p.route : 'main',
      direction: p.direction === 'down' ? 'down' : 'up',
      stop: typeof p.stop === 'string' ? p.stop : null,
    };
  } catch {
    return { route: 'main', direction: 'up', stop: null };
  }
}

function savePrefs(prefs) {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // Storage may be blocked; the choice still applies for this visit.
  }
}

/** Stops served in this route and direction, in the order the bus reaches them. */
export function stopsFor(data, route, direction) {
  const runs = (data?.departures || []).filter(d => d.route === route && d.direction === direction);
  const order = [];
  [...runs].sort((a, b) => b.stops.length - a.stops.length).forEach(d => d.stops.forEach((s, i) => {
    // A bus's last stop is where you get off, so only list stops you can board at.
    if (i < d.stops.length - 1 && !order.includes(s.stop)) order.push(s.stop);
  }));
  return order;
}

/** Buses leaving `stop` on `day`, with the time they reach it. */
export function departuresFrom(data, { route, direction, stop }, day) {
  return (data?.departures || [])
    .filter(d => d.route === route && d.direction === direction && d.days.includes(day))
    .map(d => {
      const i = d.stops.findIndex(s => s.stop === stop);
      return i >= 0 && i < d.stops.length - 1 ? { ...d, at: d.stops[i].time, key: `${d.line}-${d.time}-${d.stops[0].stop}` } : null;
    })
    .filter(Boolean)
    .sort((a, b) => toMin(a.at) - toMin(b.at));
}

/** Notices for this route that cover `date`. */
export function noticesOn(data, route, date) {
  return (data?.notices || []).filter(n => (n.route === 'all' || n.route === route) && n.start_date <= date && date <= n.end_date);
}

export function useStopNames(data) {
  return useMemo(() => Object.fromEntries((data?.stops || []).map(s => [s.name, s.name_en || s.name])), [data]);
}

export function useTaipeiClock() {
  const [now, setNow] = useState(taipeiNow);
  useEffect(() => {
    const t = setInterval(() => setNow(taipeiNow()), 20000);
    return () => clearInterval(t);
  }, []);
  return now;
}

function LineBadge({ line }) {
  return <span className={`line-badge line-${line}`}>{LINES[line] || line}</span>;
}

/* ---------------------------------------------------------------- admin notices */

function NoticeForm({ onAdded }) {
  const toast = useToast();
  const today = taipeiNow().date;
  const [form, setForm] = useState({ message: '', route: 'all', start_date: today, end_date: today, no_service: true });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

  async function submit(e) {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const d = await api('/shuttle/notices', { method: 'POST', body: form });
      toast('Notice posted');
      onAdded(d.notice);
      setForm(f => ({ ...f, message: '' }));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate>
      <div className="grid-form">
        <div className="full">
          <label className="label" htmlFor="sn-msg">Notice</label>
          <input id="sn-msg" className="input" maxLength={200} placeholder="e.g. No buses 12/25–12/27 (Constitution Day)"
            value={form.message} onChange={e => set('message', e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="sn-from">From</label>
          <input id="sn-from" className="input" type="date" value={form.start_date} onChange={e => set('start_date', e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="sn-to">To</label>
          <input id="sn-to" className="input" type="date" value={form.end_date} onChange={e => set('end_date', e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="sn-route">Applies to</label>
          <select id="sn-route" className="select" value={form.route} onChange={e => set('route', e.target.value)}>
            <option value="all">All buses</option>
            <option value="main">Campus loop</option>
            <option value="nanda">Nanda shuttle</option>
          </select>
        </div>
        <label className="row-sm" style={{ alignSelf: 'end', paddingBottom: 10, fontSize: 14 }}>
          <input type="checkbox" checked={form.no_service} onChange={e => set('no_service', e.target.checked)} />
          No buses on these days
        </label>
      </div>
      {error && <div style={{ marginTop: 12 }}><Alert>{error}</Alert></div>}
      <button type="submit" className="btn btn-primary btn-sm" style={{ marginTop: 12 }} disabled={busy}>
        {busy && <Spinner />}Post notice
      </button>
    </form>
  );
}

/* ---------------------------------------------------------------- page */

export function Shuttle() {
  const { user, error: userError } = useCurrentUser();
  const toast = useToast();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [prefs, setPrefs] = useState(readPrefs);
  const now = useTaipeiClock();
  const [day, setDay] = useState(() => taipeiNow().day);
  const [removing, setRemoving] = useState(null);
  const [showEarlier, setShowEarlier] = useState(false);
  const stopNames = useStopNames(data);

  useEffect(() => {
    if (user) api('/shuttle').then(setData).catch(err => setError(err.message));
  }, [user]);

  const stops = useMemo(() => stopsFor(data, prefs.route, prefs.direction), [data, prefs.route, prefs.direction]);
  const stop = stops.includes(prefs.stop) ? prefs.stop : stops[0];

  function update(change) {
    const next = { ...prefs, stop, ...change };
    setPrefs(next);
    savePrefs(next);
  }

  async function removeNotice() {
    try {
      await api(`/shuttle/notices/${removing.id}`, { method: 'DELETE' });
      setData(d => ({ ...d, notices: d.notices.filter(n => n.id !== removing.id) }));
      toast('Notice removed');
    } catch (err) {
      toast(err.message, 'error');
    }
    setRemoving(null);
  }

  if (userError) return <AppShell><div className="page"><Alert>{userError}</Alert></div></AppShell>;

  const isToday = day === now.day;
  const date = addDays(now.date, (day - now.day + 7) % 7);
  const view = { ...prefs, stop };
  const rows = data?.available ? departuresFrom(data, view, day) : [];
  const upcoming = isToday ? rows.filter(r => toMin(r.at) >= now.min) : [];
  // Today, buses that have already left are folded away behind a button.
  const hiddenCount = isToday && !showEarlier ? rows.length - upcoming.length : 0;
  const shownRows = hiddenCount ? upcoming : rows;
  const dayNotices = noticesOn(data, prefs.route, date);
  const noService = dayNotices.some(n => n.no_service);
  const valid = data?.valid?.[prefs.route];
  const expired = valid && now.date > valid.to;
  const routeNotices = (data?.notices || []).filter(n => n.route === 'all' || n.route === prefs.route);

  return (
    <AppShell user={user}>
      <div className="page">
        <PageHead title="Shuttle bus"
          description="NTHU campus buses: when the next one leaves your stop." />

        {error && <Alert>{error}</Alert>}
        {!data && !error && <div className="card card-pad"><div className="skeleton" style={{ height: 320 }} /></div>}
        {data && !data.available && (
          <Alert>The bus timetable couldn't be loaded right now. Try again in a few minutes, or see the{' '}
            <a href={data.official.main} target="_blank" rel="noreferrer">official timetable</a>.</Alert>
        )}

        {data?.available && (
          <>
            {routeNotices.length > 0 && (
              <div className="stack-sm" style={{ marginBottom: 16 }}>
                {routeNotices.map(n => (
                  <div key={n.id} className={`alert ${n.no_service ? 'alert-warning' : 'alert-info'}`} style={{ alignItems: 'center' }}>
                    <Icon name="alert" size={16} />
                    <div className="grow">
                      <span className="strong">{n.start_date === n.end_date ? fmtDate(n.start_date) : `${fmtDate(n.start_date)} – ${fmtDate(n.end_date)}`}:</span>{' '}
                      {n.message}
                    </div>
                    {user?.is_admin && (
                      <button type="button" className="btn btn-ghost btn-icon btn-sm" aria-label="Remove notice" onClick={() => setRemoving(n)}>
                        <Icon name="trash" size={14} />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
            {expired && (
              <div className="alert alert-warning" style={{ marginBottom: 16 }}>
                <Icon name="alert" size={16} />
                <div>This timetable ended on {fmtDate(valid.to)}. NTHU may not have published the next one yet, so check the{' '}
                  <a href={data.official[prefs.route]} target="_blank" rel="noreferrer">official page</a>.</div>
              </div>
            )}

            <section className="card card-pad shuttle-controls" aria-label="Choose your bus">
              <div className="shuttle-pickers">
                <div>
                  <div className="label">Bus</div>
                  <Segmented label="Bus" value={prefs.route} onChange={route => update({ route, stop: null })}
                    options={Object.entries(ROUTES).map(([value, r]) => ({ value, label: r.label }))} />
                </div>
                <div>
                  <div className="label">Direction</div>
                  <Segmented label="Direction" value={prefs.direction} onChange={direction => update({ direction, stop: null })}
                    options={['up', 'down'].map(value => ({ value, label: ROUTES[prefs.route][value] }))} />
                </div>
                <div className="shuttle-stop">
                  <label className="label" htmlFor="sh-stop">Your stop</label>
                  <select id="sh-stop" className="select" value={stop || ''} onChange={e => update({ stop: e.target.value })}>
                    {stops.map(s => <option key={s} value={s}>{stopNames[s] || s}</option>)}
                  </select>
                </div>
              </div>
            </section>

            {isToday && !noService && (
              <section className="card bus-hero" aria-live="polite">
                {upcoming.length ? (
                  <>
                    <div>
                      <div className="eyebrow">Next bus from {stopNames[stop] || stop}</div>
                      <div className="bus-count">{countdown(toMin(upcoming[0].at) - now.min)}</div>
                      <div className="row-sm wrap" style={{ marginTop: 8 }}>
                        <span className="strong">{upcoming[0].at}</span>
                        <LineBadge line={upcoming[0].line} />
                        {BUSES[upcoming[0].bus] && <span className="badge badge-neutral">{BUSES[upcoming[0].bus]}</span>}
                      </div>
                    </div>
                    {upcoming.length > 1 && (
                      <div className="bus-then">
                        <div className="subtle xs">Then</div>
                        {upcoming.slice(1, 4).map(r => (
                          <div key={r.key} className="row-sm">
                            <span className="strong" style={{ fontVariantNumeric: 'tabular-nums' }}>{r.at}</span>
                            <span className="subtle small">in {countdown(toMin(r.at) - now.min)}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                ) : (
                  <div>
                    <div className="eyebrow">Next bus from {stopNames[stop] || stop}</div>
                    <div className="bus-count" style={{ fontSize: 22 }}>{rows.length ? 'No more buses today' : 'No buses today'}</div>
                    <div className="subtle small" style={{ marginTop: 6 }}>Pick another day below to see its times.</div>
                  </div>
                )}
              </section>
            )}

            <section className="card" aria-labelledby="sh-list">
              <div className="card-head" style={{ flexWrap: 'wrap', gap: 10 }}>
                <h2 id="sh-list">{isToday ? 'Today' : DAY_LONG[day]} · {ROUTES[prefs.route][prefs.direction]}</h2>
                <div style={{ overflowX: 'auto', maxWidth: '100%' }}>
                  <Segmented label="Day" value={day} onChange={setDay}
                    options={DAY_NAMES.map((d, i) => ({ value: i, label: i === now.day ? 'Today' : d }))} />
                </div>
              </div>
              {noService ? (
                <div className="card-body">
                  <div className="alert alert-warning"><Icon name="alert" size={16} />
                    <div>No {prefs.route === 'main' ? 'campus buses' : 'Nanda shuttles'} on {DAY_LONG[day]} {fmtDate(date)}: {dayNotices.find(n => n.no_service).message}</div>
                  </div>
                </div>
              ) : rows.length === 0 ? (
                <div className="card-body">
                  <p className="none">
                    {prefs.route === 'main' && day === 6 ? 'No campus buses on Sundays.'
                      : `No buses from ${stopNames[stop] || stop} on ${DAY_LONG[day]}s.`}
                  </p>
                </div>
              ) : (
                <ul className="bus-list">
                  {hiddenCount > 0 && (
                    <li>
                      <button type="button" className="bus-earlier" onClick={() => setShowEarlier(true)}>
                        Show {hiddenCount} earlier bus{hiddenCount === 1 ? '' : 'es'} today
                      </button>
                    </li>
                  )}
                  {shownRows.map(r => {
                    const gone = isToday && toMin(r.at) < now.min;
                    const next = isToday && upcoming[0]?.key === r.key;
                    return (
                      <li key={r.key}>
                        <details className={`bus-row${gone ? ' gone' : ''}${next ? ' next' : ''}`}>
                          <summary>
                            <span className="bus-time">{r.at}</span>
                            <span className="grow row-sm wrap" style={{ rowGap: 4 }}>
                              <LineBadge line={r.line} />
                              {BUSES[r.bus] && <span className="badge badge-neutral">{BUSES[r.bus]}</span>}
                              {r.notes.map(n => <span key={n} className="badge badge-neutral">{n}</span>)}
                            </span>
                            {next && <span className="badge badge-strong badge-dot">Next</span>}
                            <Icon name="chevronRight" size={15} className="subtle bus-chevron" />
                          </summary>
                          <ol className="bus-stops">
                            {r.stops.map(s => (
                              <li key={s.stop} className={s.stop === stop ? 'here' : ''}>
                                <span className="bus-time">{s.time}</span>
                                <span>{stopNames[s.stop] || s.stop}<span className="subtle xs"> · {s.stop}</span></span>
                              </li>
                            ))}
                          </ol>
                        </details>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            <div className="stack-sm subtle xs" style={{ marginTop: 12 }}>
              {prefs.route === 'nanda' && prefs.direction === 'up' && (
                <p>Buses to Nanda: at main-campus stops you can get on but not off, so ride to the Nanda gate.</p>
              )}
              {prefs.route === 'nanda' && <p>Nanda shuttles also run on Saturdays and Sundays. City bus 83 needs a normal bus fare.</p>}
              {prefs.route === 'main' && <p>Campus buses run Monday to Saturday, not on Sundays or national holidays.</p>}
              <p>
                Times come from NTHU General Affairs ({' '}
                <a href={data.official.main} target="_blank" rel="noreferrer">campus loop</a> ·{' '}
                <a href={data.official.nanda} target="_blank" rel="noreferrer">Nanda shuttle</a>), via the NTHU Student
                Association's open data, and are checked daily
                {valid ? `. This timetable runs ${fmtDate(valid.from)} – ${fmtDate(valid.to)}` : ''}.
                Buses can run late in traffic, especially around periods 3 and 7.
              </p>
            </div>

            {user?.is_admin && (
              <section className="card card-pad" style={{ marginTop: 16 }} aria-labelledby="sh-admin">
                <h2 id="sh-admin" style={{ fontSize: 15, marginBottom: 4 }}>Post a service notice</h2>
                <p className="subtle small" style={{ marginBottom: 14 }}>
                  Only admins see this. Use it for holidays and changes the timetable doesn't include.
                  It disappears by itself after the end date.
                </p>
                <NoticeForm onAdded={n => setData(d => ({ ...d, notices: [...d.notices, n].sort((a, b) => a.start_date.localeCompare(b.start_date)) }))} />
              </section>
            )}
          </>
        )}
      </div>
      {removing && (
        <ConfirmModal title="Remove this notice?" confirmLabel="Remove" danger onConfirm={removeNotice} onClose={() => setRemoving(null)}>
          “{removing.message}” will no longer show on the Shuttle page.
        </ConfirmModal>
      )}
    </AppShell>
  );
}

/* ---------------------------------------------------------------- Home card */

export function NextShuttleCard({ data }) {
  const now = useTaipeiClock();
  const stopNames = useStopNames(data);
  const prefs = readPrefs();
  const stops = stopsFor(data, prefs.route, prefs.direction);
  const stop = stops.includes(prefs.stop) ? prefs.stop : stops[0];
  const route = ROUTES[prefs.route];

  let body;
  if (data === null) body = <div className="skeleton" style={{ height: 56 }} />;
  else if (!data || !data.available || !stop) body = <span className="none">Couldn't load the bus times.</span>;
  else {
    const off = noticesOn(data, prefs.route, now.date).find(n => n.no_service);
    const next = departuresFrom(data, { ...prefs, stop }, now.day).filter(r => toMin(r.at) >= now.min).slice(0, 3);
    body = (
      <>
        <div className="subtle small truncate" style={{ marginBottom: 8 }}>{route.label} · {route[prefs.direction]} · from {stopNames[stop] || stop}</div>
        {off ? <span className="none">No buses today: {off.message}</span>
          : next.length === 0 ? <span className="none">No more buses today.</span> : (
            <div className="row-sm wrap" style={{ alignItems: 'baseline', columnGap: 14 }}>
              <span style={{ fontSize: 22, fontWeight: 600, letterSpacing: '-0.02em' }}>{countdown(toMin(next[0].at) - now.min)}</span>
              <span className="strong">{next[0].at}</span>
              <LineBadge line={next[0].line} />
              {next.length > 1 && <span className="subtle small">then {next.slice(1).map(r => r.at).join(', ')}</span>}
            </div>
          )}
      </>
    );
  }
  return (
    <section className="card" aria-labelledby="bus-h">
      <div className="card-head">
        <h2 id="bus-h">Next shuttle</h2>
        <Link to="/shuttle" className="btn btn-ghost btn-sm">Shuttle <Icon name="arrowRight" size={14} /></Link>
      </div>
      <div className="card-body">{body}</div>
    </section>
  );
}
