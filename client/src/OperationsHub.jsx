import { useCallback, useEffect, useState } from "react";
import {
  createAnnouncement,
  createOperationalTask,
  getAnnouncements,
  getEventFeedbackAnalytics,
  getEventReadiness,
  getEvents,
  getEventSessions,
  getIncidents,
  getNotificationPreferences,
  getOperationalTasks,
  updateNotificationPreferences,
  updateOperationalTask,
} from "./api";
import "./OperationsHub.css";

function isManager(user) {
  const r = String(user?.role || "").trim().toLowerCase();
  return r === "admin" || r === "administrator" || r === "organizer";
}

export default function OperationsHub({ user }) {
  const manager = isManager(user);
  const [tab, setTab] = useState(manager ? "tasks" : "announcements");
  const [events, setEvents] = useState([]);
  const [selectedEventId, setSelectedEventId] = useState("");
  const [tasks, setTasks] = useState([]);
  const [readiness, setReadiness] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [announcements, setAnnouncements] = useState([]);
  const [incidents, setIncidents] = useState([]);
  const [analytics, setAnalytics] = useState(null);
  const [prefs, setPrefs] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [taskForm, setTaskForm] = useState({ title: "", priority: "MEDIUM" });
  const [annForm, setAnnForm] = useState({ title: "", message: "", announcement_type: "GENERAL" });

  const loadBase = useCallback(async () => {
    try {
      const [evRes, pRes] = await Promise.all([getEvents(), getNotificationPreferences()]);
      const list = Array.isArray(evRes) ? evRes : evRes?.events || [];
      setEvents(list);
      setPrefs(pRes?.preferences || null);
      if (list.length > 0 && !selectedEventId) {
        setSelectedEventId(list[0].id || list[0]._id || "");
      }
    } catch (err) {
      setError(err.message || "Unable to load events.");
    }
  }, [selectedEventId]);

  const loadEvent = useCallback(async (evId) => {
    if (!evId) return;
    try {
      const [sessRes, annRes, incRes] = await Promise.all([
        getEventSessions(evId),
        getAnnouncements(evId, "ALL"),
        getIncidents(evId),
      ]);
      setSessions(sessRes?.sessions || []);
      setAnnouncements(annRes?.announcements || []);
      setIncidents(incRes?.incidents || []);

      if (manager) {
        const [tRes, rRes, aRes] = await Promise.all([
          getOperationalTasks(evId),
          getEventReadiness(evId),
          getEventFeedbackAnalytics(evId),
        ]);
        setTasks(tRes?.tasks || []);
        setReadiness(rRes);
        setAnalytics(aRes);
      }
    } catch (err) {
      setError(err.message || "Unable to load event operations.");
    }
  }, [manager]);

  useEffect(() => {
    const t = setTimeout(() => {
      loadBase();
    }, 0);
    return () => clearTimeout(t);
  }, [loadBase]);

  useEffect(() => {
    const t = setTimeout(() => {
      loadEvent(selectedEventId);
    }, 0);
    return () => clearTimeout(t);
  }, [selectedEventId, loadEvent]);

  async function runAction(fn, msg) {
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(msg);
      await loadEvent(selectedEventId);
    } catch (err) {
      setError(err.message || "Action failed.");
    }
  }

  async function handleTogglePref(key) {
    if (!prefs) return;
    const next = { ...prefs, [key]: !prefs[key] };
    setPrefs(next);
    try {
      await updateNotificationPreferences(next);
      setNotice("Notification preferences saved.");
    } catch (err) {
      setError(err.message || "Failed to save preferences.");
    }
  }

  return (
    <section className="oh-page">
      <header className="oh-header">
        <h2>Operations, Communication & Feedback</h2>
        <p style={{ margin: 0, color: "#625c7d", fontSize: 13 }}>
          Tasks, readiness score, room schedules, announcements, incidents, feedback analytics & preferences.
        </p>
      </header>

      {error && <div className="oh-alert error" role="alert">{error}</div>}
      {notice && <div className="oh-alert ok" role="status">{notice}</div>}

      <div className="oh-panel" style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginTop: 12 }}>
        <label htmlFor="oh-ev" style={{ fontWeight: 600, fontSize: 13 }}>Event:</label>
        <select id="oh-ev" className="oh-select" value={selectedEventId} onChange={(e) => setSelectedEventId(e.target.value)}>
          {events.map((ev) => (
            <option key={ev.id || ev._id} value={ev.id || ev._id}>{ev.name}</option>
          ))}
        </select>
      </div>

      <div className="oh-tabs">
        {manager && (
          <>
            <button type="button" className={`oh-tab ${tab === "tasks" ? "active" : ""}`} onClick={() => setTab("tasks")}>Tasks & Readiness</button>
            <button type="button" className={`oh-tab ${tab === "feedback" ? "active" : ""}`} onClick={() => setTab("feedback")}>Feedback Analytics</button>
          </>
        )}
        <button type="button" className={`oh-tab ${tab === "sessions" ? "active" : ""}`} onClick={() => setTab("sessions")}>Sessions ({sessions.length})</button>
        <button type="button" className={`oh-tab ${tab === "announcements" ? "active" : ""}`} onClick={() => setTab("announcements")}>Announcements ({announcements.length})</button>
        <button type="button" className={`oh-tab ${tab === "incidents" ? "active" : ""}`} onClick={() => setTab("incidents")}>Incidents ({incidents.length})</button>
        <button type="button" className={`oh-tab ${tab === "prefs" ? "active" : ""}`} onClick={() => setTab("prefs")}>Preferences</button>
      </div>

      {tab === "tasks" && manager && (
        <>
          {readiness && (
            <div className="oh-stats">
              <div className="oh-stat"><strong>{readiness.readiness_percent}%</strong><span>Readiness Score</span></div>
              <div className="oh-stat"><strong>{readiness.completed_tasks} / {readiness.total_tasks}</strong><span>Tasks Done</span></div>
              <div className="oh-stat"><strong>{readiness.blocked_tasks}</strong><span>Blocked</span></div>
              <div className="oh-stat"><strong>{readiness.open_critical_incidents}</strong><span>Critical Incidents</span></div>
            </div>
          )}
          <div className="oh-panel">
            <form
              className="oh-form-row"
              onSubmit={(e) => {
                e.preventDefault();
                if (!taskForm.title.trim()) return;
                runAction(async () => {
                  await createOperationalTask({ event_id: selectedEventId, ...taskForm });
                  setTaskForm({ title: "", priority: "MEDIUM" });
                }, "Task created.");
              }}
            >
              <input placeholder="New task title" value={taskForm.title} onChange={(e) => setTaskForm((p) => ({ ...p, title: e.target.value }))} required />
              <select value={taskForm.priority} onChange={(e) => setTaskForm((p) => ({ ...p, priority: e.target.value }))}>
                <option value="LOW">LOW</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="HIGH">HIGH</option>
                <option value="URGENT">URGENT</option>
              </select>
              <button type="submit" className="oh-btn">Add Task</button>
            </form>
            <div className="oh-table-wrap">
              <table className="oh-table">
                <thead><tr><th>Task</th><th>Priority</th><th>Status</th><th>Action</th></tr></thead>
                <tbody>
                  {tasks.map((t) => (
                    <tr key={t.id}>
                      <td><strong>{t.title}</strong></td>
                      <td><span className="oh-badge">{t.priority}</span></td>
                      <td><span className="oh-badge">{t.status}</span></td>
                      <td>
                        {t.status !== "COMPLETED" && (
                          <button type="button" className="oh-btn secondary" onClick={() => runAction(() => updateOperationalTask(t.id, { status: "COMPLETED" }), "Task completed.")}>
                            Mark Done
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {tasks.length === 0 && <tr><td colSpan={4} style={{ textAlign: "center", color: "#7c7794" }}>No operational tasks yet.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}

      {tab === "announcements" && (
        <div className="oh-panel">
          {manager && (
            <form
              className="oh-form-row"
              onSubmit={(e) => {
                e.preventDefault();
                if (!annForm.title.trim()) return;
                runAction(async () => {
                  await createAnnouncement({ event_id: selectedEventId, ...annForm, status: "PUBLISHED" });
                  setAnnForm({ title: "", message: "", announcement_type: "GENERAL" });
                }, "Announcement published.");
              }}
            >
              <input placeholder="Title" value={annForm.title} onChange={(e) => setAnnForm((p) => ({ ...p, title: e.target.value }))} required />
              <input placeholder="Message" value={annForm.message} onChange={(e) => setAnnForm((p) => ({ ...p, message: e.target.value }))} required />
              <select value={annForm.announcement_type} onChange={(e) => setAnnForm((p) => ({ ...p, announcement_type: e.target.value }))}>
                <option value="GENERAL">GENERAL</option>
                <option value="IMPORTANT">IMPORTANT</option>
                <option value="SCHEDULE_UPDATE">SCHEDULE_UPDATE</option>
                <option value="VENUE_UPDATE">VENUE_UPDATE</option>
                <option value="EMERGENCY">EMERGENCY</option>
              </select>
              <button type="submit" className="oh-btn">Publish</button>
            </form>
          )}
          {announcements.map((a) => (
            <div key={a.id} style={{ padding: "10px 0", borderBottom: "1px solid #f0eef7" }}>
              <strong>{a.title}</strong> <span className="oh-badge">{a.announcement_type}</span>
              <p style={{ margin: "4px 0 0", color: "#625c7d", fontSize: 13 }}>{a.message}</p>
            </div>
          ))}
          {announcements.length === 0 && <p style={{ color: "#7c7794" }}>No announcements for this event.</p>}
        </div>
      )}

      {tab === "sessions" && (
        <div className="oh-panel">
          {sessions.length === 0 ? (
            <p style={{ color: "#7c7794" }}>No sessions scheduled yet.</p>
          ) : (
            <div className="oh-table-wrap">
              <table className="oh-table">
                <thead><tr><th>Title</th><th>Date</th><th>Time</th><th>Room</th><th>Speaker</th></tr></thead>
                <tbody>
                  {sessions.map((s) => (
                    <tr key={s.id}><td><strong>{s.title}</strong></td><td>{s.session_date}</td><td>{s.start_time}–{s.end_time}</td><td>{s.room}</td><td>{s.speaker || "TBA"}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === "incidents" && (
        <div className="oh-panel">
          {incidents.length === 0 ? (
            <p style={{ color: "#7c7794" }}>No incidents reported.</p>
          ) : (
            <div className="oh-table-wrap">
              <table className="oh-table">
                <thead><tr><th>Title</th><th>Severity</th><th>Status</th><th>Category</th></tr></thead>
                <tbody>
                  {incidents.map((i) => (
                    <tr key={i.id}><td><strong>{i.title}</strong></td><td><span className="oh-badge">{i.severity}</span></td><td><span className="oh-badge">{i.status}</span></td><td>{i.category}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === "feedback" && manager && analytics && (
        <div className="oh-stats">
          <div className="oh-stat"><strong>{analytics.average_overall_rating} / 5</strong><span>Average Rating</span></div>
          <div className="oh-stat"><strong>{analytics.total_submissions}</strong><span>Submissions</span></div>
          <div className="oh-stat"><strong>{analytics.participation_rate_percent}%</strong><span>Participation Rate</span></div>
          <div className="oh-stat"><strong>{analytics.average_venue_rating} / 5</strong><span>Venue Rating</span></div>
        </div>
      )}

      {tab === "prefs" && prefs && (
        <div className="oh-panel">
          {Object.entries(prefs).map(([key, val]) => (
            <div key={key} className="oh-pref-row">
              <span>{key.replaceAll("_", " ")}</span>
              <button type="button" className={val ? "oh-btn" : "oh-btn secondary"} onClick={() => handleTogglePref(key)}>
                {val ? "Enabled" : "Disabled"}
              </button>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
