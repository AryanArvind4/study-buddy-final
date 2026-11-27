import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';
import { useCurrentUser } from '../hooks';
import { semesterLabel } from '../utils';
import {
  Alert, AppShell, ConfirmModal, EmptyState, Icon, Loading, Modal, PageHead, Segmented, Spinner, useToast,
} from './ui';

export const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const DAY_LONG = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const COURSE_COLORS = ['indigo', 'violet', 'sky', 'emerald', 'amber', 'rose'];
const EVENT_COLORS = ['slate', 'indigo', 'violet', 'sky', 'emerald', 'amber', 'rose'];
const PX_PER_MIN = 1.05;

export const toMin = hhmm => {
  const [h, m] = hhmm.split(':').map(Number);
  return h * 60 + m;
};
const fromMin = m => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
export const todayIndex = () => (new Date().getDay() + 6) % 7; // 0 = Monday

function hashColor(code) {
  let h = 0;
  for (let i = 0; i < code.length; i++) h = (h * 31 + code.charCodeAt(i)) >>> 0;
  return COURSE_COLORS[h % COURSE_COLORS.length];
}

/** Flatten courses and events into one list of items per occurrence. */
export function buildItems(data) {
  const items = [];
  (data?.courses || []).forEach(c => {
    const color = hashColor(c.code || c.name_zh);
    c.blocks.forEach((b, i) => items.push({
      key: `c-${c.code}-${i}`, kind: 'course', day: b.day, start: b.start, end: b.end,
      title: c.name_en || c.name_zh, subtitle: b.room, color, course: c, block: b,
    }));
  });
  (data?.events || []).forEach(e => e.days.forEach(d => items.push({
    key: `e-${e.id}-${d}`, kind: 'event', day: d, start: e.start, end: e.end,
    title: e.title, subtitle: e.location, color: e.color, event: e,
  })));
  return items.sort((a, b) => a.day - b.day || toMin(a.start) - toMin(b.start));
}

/** Give overlapping items side-by-side lanes; mark them as clashes. */
function layoutDay(dayItems) {
  const out = dayItems.map(i => ({ ...i, lane: 0, lanes: 1, clash: false }));
  let cluster = [];
  let clusterEnd = -1;
  const flush = () => {
    const laneEnds = [];
    cluster.forEach(it => {
      let lane = laneEnds.findIndex(end => end <= toMin(it.start));
      if (lane === -1) {
        lane = laneEnds.length;
        laneEnds.push(0);
      }
      laneEnds[lane] = toMin(it.end);
      it.lane = lane;
    });
    cluster.forEach(it => {
      it.lanes = laneEnds.length;
      it.clash = laneEnds.length > 1;
    });
  };
  out.forEach(it => {
    if (cluster.length && toMin(it.start) >= clusterEnd) {
      flush();
      cluster = [];
      clusterEnd = -1;
    }
    cluster.push(it);
    clusterEnd = Math.max(clusterEnd, toMin(it.end));
  });
  if (cluster.length) flush();
  return out;
}

export function findClashes(items) {
  const clashes = [];
  for (let i = 0; i < items.length; i++) {
    for (let j = i + 1; j < items.length; j++) {
      const a = items[i];
      const b = items[j];
      if (a.day === b.day && toMin(a.start) < toMin(b.end) && toMin(b.start) < toMin(a.end)) clashes.push([a, b]);
    }
  }
  return clashes;
}

/* ---------------------------------------------------------------- event editor */

function EventModal({ event, defaultDay, onClose, onSaved, onDeleted }) {
  const toast = useToast();
  const [form, setForm] = useState(() => event ? { ...event } : {
    title: '', days: [defaultDay ?? todayIndex()], start: '18:30', end: '20:00', location: '', note: '', color: 'slate',
  });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

  async function save(e) {
    e.preventDefault();
    setError('');
    if (!form.title.trim()) return setError('Give the event a name.');
    if (!form.days.length) return setError('Pick at least one day.');
    if (!form.start || !form.end || toMin(form.end) <= toMin(form.start)) return setError('The end time must be after the start time.');
    setBusy(true);
    const body = { title: form.title, days: form.days, start: form.start, end: form.end, location: form.location, note: form.note, color: form.color };
    try {
      const d = event
        ? await api(`/events/${event.id}`, { method: 'PATCH', body })
        : await api('/events', { method: 'POST', body });
      toast(event ? 'Event updated' : 'Event added to your timetable');
      onSaved(d.event);
      onClose();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await api(`/events/${event.id}`, { method: 'DELETE' });
      toast('Event deleted');
      onDeleted(event.id);
      onClose();
    } catch (err) {
      setError(err.message);
      setBusy(false);
      setConfirmDelete(false);
    }
  }

  if (confirmDelete) {
    return (
      <ConfirmModal title={`Delete “${event.title}”?`} confirmLabel="Delete event" danger busy={busy}
        onConfirm={remove} onClose={() => setConfirmDelete(false)}>
        It will be removed from every day it repeats on.
      </ConfirmModal>
    );
  }

  return (
    <Modal title={event ? 'Edit event' : 'Add an event'}
      description="Repeats every week, like a club meeting, part-time job or gym time."
      onClose={onClose}
      footer={(
        <>
          {event && (
            <button type="button" className="btn btn-ghost" style={{ marginRight: 'auto', color: 'var(--danger-text)' }}
              onClick={() => setConfirmDelete(true)} disabled={busy}>
              <Icon name="trash" size={15} />Delete
            </button>
          )}
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>Cancel</button>
          <button type="submit" form="event-form" className="btn btn-primary" disabled={busy}>
            {busy ? <><Spinner /> Saving…</> : event ? 'Save changes' : 'Add event'}
          </button>
        </>
      )}>
      <form id="event-form" onSubmit={save} noValidate>
        <div className="grid-form">
          <div className="full">
            <label className="label" htmlFor="ev-title">Name</label>
            <input id="ev-title" className="input" maxLength={60} autoFocus placeholder="e.g. Badminton club"
              value={form.title} onChange={e => set('title', e.target.value)} />
          </div>
          <div className="full">
            <div className="label">Days</div>
            <div className="pill-group" role="group" aria-label="Days">
              {DAY_NAMES.map((d, i) => (
                <label key={d} className="pill">
                  <input type="checkbox" checked={form.days.includes(i)}
                    onChange={() => set('days', form.days.includes(i) ? form.days.filter(x => x !== i) : [...form.days, i])} />
                  <span>{d}</span>
                </label>
              ))}
            </div>
          </div>
          <div>
            <label className="label" htmlFor="ev-start">Starts</label>
            <input id="ev-start" className="input" type="time" min="06:00" value={form.start} onChange={e => set('start', e.target.value)} />
          </div>
          <div>
            <label className="label" htmlFor="ev-end">Ends</label>
            <input id="ev-end" className="input" type="time" value={form.end} onChange={e => set('end', e.target.value)} />
          </div>
          <div className="full">
            <label className="label" htmlFor="ev-loc">Place <span className="subtle">(optional)</span></label>
            <input id="ev-loc" className="input" maxLength={80} placeholder="e.g. Gym 2F" value={form.location}
              onChange={e => set('location', e.target.value)} />
          </div>
          <div className="full">
            <div className="label">Colour</div>
            <div className="row-sm" role="radiogroup" aria-label="Colour">
              {EVENT_COLORS.map(c => (
                <button key={c} type="button" role="radio" aria-checked={form.color === c} aria-label={c}
                  className={`swatch tt-${c}${form.color === c ? ' on' : ''}`} onClick={() => set('color', c)} />
              ))}
            </div>
          </div>
          <div className="full">
            <label className="label" htmlFor="ev-note">Note <span className="subtle">(optional)</span></label>
            <textarea id="ev-note" className="textarea" style={{ minHeight: 64 }} maxLength={300} value={form.note}
              onChange={e => set('note', e.target.value)} />
          </div>
        </div>
        {error && <div style={{ marginTop: 14 }}><Alert>{error}</Alert></div>}
      </form>
    </Modal>
  );
}

/* ---------------------------------------------------------------- course details */

function CourseModal({ item, onClose }) {
  const c = item.course;
  return (
    <Modal title={c.name_en || c.name_zh} description={c.name_en ? c.name_zh : ''} onClose={onClose}>
      <div className="stack">
        <div className="row-sm wrap">
          {c.code && <span className="code-tag">{c.code}</span>}
          {c.credits != null && <span className="badge badge-neutral">{c.credits} credits</span>}
          {c.language && <span className="badge badge-neutral">{c.language === '英' ? 'Taught in English' : c.language === '中' ? 'Taught in Chinese' : c.language}</span>}
        </div>
        <div>
          <div className="label">When and where</div>
          {c.blocks.map((b, i) => (
            <div key={i} className="info-row">
              <Icon name="clock" size={16} />
              <div>
                {DAY_LONG[b.day]} · {b.start}–{b.end}
                <div className="subtle small">Periods {b.periods.join(', ')}{b.room ? ` · ${b.room}` : ''}</div>
              </div>
            </div>
          ))}
        </div>
        {c.teachers?.length > 0 && (
          <div>
            <div className="label">Teacher{c.teachers.length > 1 ? 's' : ''}</div>
            <p className="small">{c.teachers.map(t => [t.zh, t.en].filter(Boolean).join(' · ')).join(', ')}</p>
          </div>
        )}
        <p className="subtle xs">From NTHU's official course list. Changes there show up here within a day.</p>
      </div>
    </Modal>
  );
}

/* ---------------------------------------------------------------- views */

function WeekGrid({ items, days, onOpen }) {
  const allMins = items.flatMap(i => [toMin(i.start), toMin(i.end)]);
  const startMin = Math.min(toMin('08:00'), ...allMins);
  const endMin = Math.max(toMin('18:20'), ...allMins);
  const height = (endMin - startMin) * PX_PER_MIN;
  const today = todayIndex();
  const nowMin = new Date().getHours() * 60 + new Date().getMinutes();
  const hours = [];
  for (let m = Math.ceil(startMin / 60) * 60; m <= endMin; m += 60) hours.push(m);

  return (
    <div className="tt-week" style={{ gridTemplateColumns: `52px repeat(${days.length}, minmax(0, 1fr))` }}>
      <div />
      {days.map(d => (
        <div key={d} className={`tt-dayhead${d === today ? ' today' : ''}`}>{DAY_NAMES[d]}</div>
      ))}
      <div className="tt-gutter" style={{ height }}>
        {hours.map(m => (
          <span key={m} className="tt-hour" style={{ top: (m - startMin) * PX_PER_MIN }}>{fromMin(m)}</span>
        ))}
      </div>
      {days.map(d => {
        const dayItems = layoutDay(items.filter(i => i.day === d));
        return (
          <div key={d} className={`tt-col${d === today ? ' today' : ''}`} style={{ height }}>
            {hours.map(m => <span key={m} className="tt-line" style={{ top: (m - startMin) * PX_PER_MIN }} />)}
            {d === today && nowMin > startMin && nowMin < endMin && (
              <span className="tt-now" style={{ top: (nowMin - startMin) * PX_PER_MIN }} aria-hidden="true" />
            )}
            {dayItems.map(it => (
              <button key={it.key} type="button" onClick={() => onOpen(it)}
                className={`tt-block tt-${it.color}${it.kind === 'event' ? ' is-event' : ''}${it.clash ? ' clash' : ''}`}
                style={{
                  top: (toMin(it.start) - startMin) * PX_PER_MIN,
                  height: Math.max((toMin(it.end) - toMin(it.start)) * PX_PER_MIN - 2, 22),
                  left: `calc(${(it.lane / it.lanes) * 100}% + 2px)`,
                  width: `calc(${100 / it.lanes}% - 4px)`,
                }}
                title={`${it.title} · ${it.start}–${it.end}${it.subtitle ? ` · ${it.subtitle}` : ''}`}>
                <span className="tt-title">{it.title}</span>
                <span className="tt-meta">{it.start}–{it.end}</span>
                {it.subtitle && <span className="tt-meta">{it.subtitle}</span>}
              </button>
            ))}
          </div>
        );
      })}
    </div>
  );
}

export function DayAgenda({ items, day, onOpen, compact }) {
  const list = items.filter(i => i.day === day);
  const clashKeys = new Set(findClashes(list).flat().map(i => i.key));
  const nowMin = new Date().getHours() * 60 + new Date().getMinutes();
  const isToday = day === todayIndex();
  if (!list.length) {
    return <p className="none" style={{ padding: compact ? 0 : '8px 0' }}>Nothing on {DAY_LONG[day]}.</p>;
  }
  return (
    <ul className="agenda-list">
      {list.map(it => {
        const live = isToday && toMin(it.start) <= nowMin && nowMin < toMin(it.end);
        const done = isToday && toMin(it.end) <= nowMin;
        return (
          <li key={it.key}>
            <button type="button" className={`agenda-item${done ? ' done' : ''}`} onClick={() => onOpen?.(it)} disabled={!onOpen}>
              <span className="agenda-time">{it.start}<span className="subtle">{it.end}</span></span>
              <span className={`agenda-bar tt-${it.color}`} />
              <span className="grow">
                <span className="agenda-title" title={it.title}>{it.title}</span>
                <span className="agenda-sub truncate">
                  {[it.subtitle, it.kind === 'event' ? 'Your event' : null].filter(Boolean).join(' · ') || ' '}
                </span>
              </span>
              {live && <span className="badge badge-strong badge-dot">Now</span>}
              {clashKeys.has(it.key) && <span className="badge badge-danger">Clash</span>}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/* ---------------------------------------------------------------- page */

export function Timetable() {
  const { user, error: userError } = useCurrentUser();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [modal, setModal] = useState(null); // {type:'course'|'event'|'new', item}
  const [day, setDay] = useState(() => Math.min(todayIndex(), 6));

  const load = useCallback(() => {
    api('/timetable').then(setData).catch(err => setError(err.message));
  }, []);
  useEffect(() => {
    if (user) load();
  }, [user, load]);

  const items = useMemo(() => buildItems(data), [data]);
  const clashes = useMemo(() => findClashes(items), [items]);
  const usedDays = new Set(items.map(i => i.day));
  const days = [0, 1, 2, 3, 4, ...[5, 6].filter(d => usedDays.has(d))];
  const credits = (data?.courses || []).concat(data?.unscheduled || []).reduce((s, c) => s + (c.credits || 0), 0);

  function onSaved(ev) {
    setData(d => ({ ...d, events: [...d.events.filter(e => e.id !== ev.id), ev] }));
  }
  function onDeleted(id) {
    setData(d => ({ ...d, events: d.events.filter(e => e.id !== id) }));
  }
  function open(it) {
    setModal(it.kind === 'course' ? { type: 'course', item: it } : { type: 'event', item: it });
  }

  if (userError) return <AppShell><div className="page"><Alert>{userError}</Alert></div></AppShell>;
  if (!user) return <AppShell><Loading /></AppShell>;

  const nothing = data && !data.courses.length && !data.unscheduled.length && !data.events.length;

  return (
    <AppShell user={user}>
      <div className="page">
        <PageHead
          title="Timetable"
          description={data ? [
            data.semester ? semesterLabel(data.semester) : null,
            `${data.courses.length + data.unscheduled.length} course${data.courses.length + data.unscheduled.length === 1 ? '' : 's'}`,
            credits ? `${credits} credits` : null,
          ].filter(Boolean).join(' · ') : 'Your classes and your own weekly events.'}
          actions={(
            <>
              <Link to="/edit-profile" className="btn btn-secondary btn-sm"><Icon name="book" size={14} />Courses</Link>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setModal({ type: 'new' })}>
                <Icon name="plus" size={14} />Add event
              </button>
            </>
          )}
        />

        {error && <Alert>{error}</Alert>}
        {!data && !error && <div className="card card-pad"><div className="skeleton" style={{ height: 360 }} /></div>}

        {nothing && (
          <EmptyState icon="calendar" title="Your timetable is empty"
            action={<Link to="/edit-profile" className="btn btn-primary">Add your courses</Link>}>
            Add this semester's courses to your profile and they appear here automatically, with times and rooms
            from NTHU's course list. You can also add your own weekly events.
          </EmptyState>
        )}

        {data && !nothing && (
          <>
            {clashes.length > 0 && (
              <div className="alert alert-error" style={{ marginBottom: 16 }}>
                <Icon name="alert" size={16} />
                <div>
                  <span className="strong">Time clash{clashes.length > 1 ? 'es' : ''}:</span>{' '}
                  {clashes.slice(0, 3).map(([a, b]) => `${a.title} and ${b.title} (${DAY_NAMES[a.day]})`).join('; ')}
                  {clashes.length > 3 ? ` and ${clashes.length - 3} more` : ''}
                </div>
              </div>
            )}

            <section className="card tt-card hide-mobile" aria-label="Week view">
              <WeekGrid items={items} days={days} onOpen={open} />
            </section>

            <section className="card card-pad show-mobile-block" aria-label="Day view">
              <div style={{ marginBottom: 14, overflowX: 'auto' }}>
                <Segmented label="Day" value={day} onChange={setDay}
                  options={DAY_NAMES.map((d, i) => ({ value: i, label: d }))
                    .filter(o => o.value < 5 || usedDays.has(o.value) || o.value === day)} />
              </div>
              <DayAgenda items={items} day={day} onOpen={open} />
            </section>

            <div className="grid-2" style={{ marginTop: 16 }}>
              <section className="card card-pad" aria-labelledby="tt-legend">
                <h2 id="tt-legend" style={{ fontSize: 15, marginBottom: 10 }}>Your events</h2>
                {data.events.length ? (
                  <ul className="agenda-list">
                    {data.events.map(e => (
                      <li key={e.id}>
                        <button type="button" className="agenda-item" onClick={() => setModal({ type: 'event', item: { event: e } })}>
                          <span className={`agenda-bar tt-${e.color}`} />
                          <span className="grow">
                            <span className="agenda-title truncate">{e.title}</span>
                            <span className="agenda-sub truncate">
                              {e.days.map(d => DAY_NAMES[d]).join(', ')} · {e.start}–{e.end}{e.location ? ` · ${e.location}` : ''}
                            </span>
                          </span>
                          <Icon name="edit" size={14} className="subtle" />
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="none">Add clubs, work shifts or gym time so your week is in one place.</p>
                )}
              </section>
              <section className="card card-pad" aria-labelledby="tt-unsched">
                <h2 id="tt-unsched" style={{ fontSize: 15, marginBottom: 10 }}>Courses without a set time</h2>
                {data.unscheduled.length ? (
                  <ul className="list">
                    {data.unscheduled.map(c => (
                      <li key={c.code || c.name_zh} className="list-item" style={{ padding: '8px 0' }}>
                        <span className="grow">
                          <span className="title" style={{ display: 'block' }}>{c.name_en || c.name_zh}</span>
                          <span className="meta">{c.code ? 'No class times in NTHU\'s list (e.g. thesis or seminar)' : 'Added by hand, so no times are known'}</span>
                        </span>
                        {c.code && <span className="code-tag">{c.code}</span>}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="none">All your courses have class times.</p>
                )}
              </section>
            </div>
            <p className="subtle xs" style={{ marginTop: 12 }}>
              Class times and rooms come from NTHU's official course list. Period times: 1 08:00, 2 09:00, 3 10:10, 4 11:10,
              n 12:10, 5 13:20, 6 14:20, 7 15:30, 8 16:30, 9 17:30, a 18:30, b 19:30, c 20:30 (50 minutes each).
            </p>
          </>
        )}
      </div>

      {modal?.type === 'course' && <CourseModal item={modal.item} onClose={() => setModal(null)} />}
      {modal?.type === 'event' && (
        <EventModal event={modal.item.event} onClose={() => setModal(null)} onSaved={onSaved} onDeleted={onDeleted} />
      )}
      {modal?.type === 'new' && (
        <EventModal defaultDay={day} onClose={() => setModal(null)} onSaved={onSaved} onDeleted={onDeleted} />
      )}
    </AppShell>
  );
}
