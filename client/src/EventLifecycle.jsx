import { useCallback, useEffect, useState } from "react";
import {
  approveLifecycleEvent,
  archiveLifecycleEvent,
  cancelLifecycleEvent,
  createCategory,
  deleteCategory,
  duplicateLifecycleEvent,
  getAdminApprovalQueue,
  getCategories,
  getEventLifecycleHistory,
  getEvents,
  getOrganizerLifecycleStats,
  publishLifecycleEvent,
  rejectLifecycleEvent,
  requestEventChanges,
  submitEventForApproval,
  toggleCategoryStatus,
  transitionLifecycleEvent,
} from "./api";
import "./EventLifecycle.css";

function isAdminUser(user) {
  const role = String(user?.role || "").trim().toLowerCase();
  return role === "admin" || role === "administrator";
}

export default function EventLifecycle({ user }) {
  const isAdmin = isAdminUser(user);
  const [tab, setTab] = useState(isAdmin ? "approvals" : "lifecycle");

  const [stats, setStats] = useState(null);
  const [events, setEvents] = useState([]);
  const [queue, setQueue] = useState([]);
  const [categories, setCategories] = useState([]);
  const [queueFilter, setQueueFilter] = useState("SUBMITTED");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [historyModal, setHistoryModal] = useState(null);

  const [catForm, setCatForm] = useState({ name: "", description: "", icon: "Tag" });

  const loadAll = useCallback(async () => {
    setError("");
    try {
      const [statsRes, eventsRes, catsRes] = await Promise.all([
        getOrganizerLifecycleStats(),
        getEvents(),
        getCategories(true),
      ]);
      setStats(statsRes);
      setEvents(Array.isArray(eventsRes) ? eventsRes : eventsRes?.events || []);
      setCategories(catsRes?.categories || []);

      if (isAdmin) {
        const qRes = await getAdminApprovalQueue(queueFilter);
        setQueue(qRes?.events || []);
      }
    } catch (err) {
      setError(err.message || "Unable to load lifecycle data.");
    } finally {
      setLoading(false);
    }
  }, [isAdmin, queueFilter]);

  useEffect(() => {
    const t = setTimeout(() => {
      setLoading(true);
      loadAll();
    }, 0);
    return () => clearTimeout(t);
  }, [loadAll]);

  async function runAction(fn, okMsg) {
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(okMsg);
      await loadAll();
    } catch (err) {
      setError(err.message || "Action failed.");
    }
  }

  async function handleReject(evId) {
    const reason = window.prompt("Enter mandatory rejection reason:");
    if (!reason || reason.trim().length < 3) return;
    await runAction(() => rejectLifecycleEvent(evId, reason.trim()), "Event rejected.");
  }

  async function handleRequestChanges(evId) {
    const reason = window.prompt("Describe the changes required:");
    if (!reason || reason.trim().length < 3) return;
    await runAction(() => requestEventChanges(evId, reason.trim()), "Changes requested.");
  }

  async function openHistory(ev) {
    try {
      const res = await getEventLifecycleHistory(ev.id || ev._id);
      setHistoryModal({ name: ev.name, status: res.lifecycle_status, history: res.history || [] });
    } catch (err) {
      setError(err.message || "Unable to load history.");
    }
  }

  async function handleCreateCategory(e) {
    e.preventDefault();
    if (!catForm.name.trim()) return;
    await runAction(async () => {
      await createCategory(catForm);
      setCatForm({ name: "", description: "", icon: "Tag" });
    }, "Category created.");
  }

  const byStatus = stats?.by_status || {};

  return (
    <section className="el-page">
      <header className="el-header">
        <div>
          <h2>Event Lifecycle & Marketplace Admin</h2>
          <p style={{ margin: "4px 0 0", color: "#625c7d", fontSize: 13 }}>
            DRAFT → SUBMITTED → APPROVED → PUBLISHED → ONGOING → COMPLETED
          </p>
        </div>
        <button type="button" className="el-btn secondary" onClick={loadAll}>
          Refresh
        </button>
      </header>

      {error && <div className="el-alert error" role="alert">{error}</div>}
      {notice && <div className="el-alert ok" role="status">{notice}</div>}

      <div className="el-tabs">
        <button type="button" className={`el-tab ${tab === "lifecycle" ? "active" : ""}`} onClick={() => setTab("lifecycle")}>
          My Event Lifecycle
        </button>
        {isAdmin && (
          <>
            <button type="button" className={`el-tab ${tab === "approvals" ? "active" : ""}`} onClick={() => setTab("approvals")}>
              Approval Queue ({byStatus.SUBMITTED || 0})
            </button>
            <button type="button" className={`el-tab ${tab === "categories" ? "active" : ""}`} onClick={() => setTab("categories")}>
              Categories ({categories.length})
            </button>
          </>
        )}
      </div>

      {stats && (
        <div className="el-stats">
          <div className="el-stat-card"><strong>{stats.total_events}</strong><span>Total Events</span></div>
          <div className="el-stat-card"><strong>{byStatus.DRAFT || 0}</strong><span>Drafts</span></div>
          <div className="el-stat-card"><strong>{byStatus.SUBMITTED || 0}</strong><span>Pending Review</span></div>
          <div className="el-stat-card"><strong>{byStatus.APPROVED || 0}</strong><span>Approved</span></div>
          <div className="el-stat-card"><strong>{byStatus.PUBLISHED || 0}</strong><span>Published</span></div>
          <div className="el-stat-card"><strong>{stats.total_registrations}</strong><span>Registrations</span></div>
        </div>
      )}

      {loading ? (
        <div className="el-panel">Loading...</div>
      ) : tab === "lifecycle" ? (
        <div className="el-panel">
          <div className="el-table-wrap">
            <table className="el-table">
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Date</th>
                  <th>State</th>
                  <th>Registered</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {events.map((ev) => {
                  const id = ev.id || ev._id;
                  const state = String(ev.lifecycle_status || "DRAFT").toUpperCase();
                  return (
                    <tr key={id}>
                      <td><strong>{ev.name}</strong><div style={{ fontSize: 11, color: "#7c7794" }}>{ev.category || ev.event_type}</div></td>
                      <td>{ev.event_date || "TBA"}</td>
                      <td><span className={`el-status ${state}`}>{state}</span></td>
                      <td>{ev.attendee_count || 0}</td>
                      <td>
                        <div className="el-actions">
                          {["DRAFT", "CHANGES_REQUESTED", "REJECTED"].includes(state) && (
                            <button type="button" className="el-btn" onClick={() => runAction(() => submitEventForApproval(id), "Submitted for approval.")}>Submit</button>
                          )}
                          {state === "APPROVED" && (
                            <button type="button" className="el-btn" onClick={() => runAction(() => publishLifecycleEvent(id), "Event published to marketplace.")}>Publish</button>
                          )}
                          {state === "PUBLISHED" && (
                            <button type="button" className="el-btn secondary" onClick={() => runAction(() => transitionLifecycleEvent(id, "ONGOING"), "Marked ongoing.")}>Start</button>
                          )}
                          {["PUBLISHED", "ONGOING"].includes(state) && (
                            <button type="button" className="el-btn secondary" onClick={() => runAction(() => transitionLifecycleEvent(id, "COMPLETED"), "Marked completed.")}>Complete</button>
                          )}
                          {["COMPLETED", "CANCELLED"].includes(state) && !ev.is_archived && (
                            <button type="button" className="el-btn secondary" onClick={() => runAction(() => archiveLifecycleEvent(id), "Event archived.")}>Archive</button>
                          )}
                          <button type="button" className="el-btn secondary" onClick={() => runAction(() => duplicateLifecycleEvent(id), "Event duplicated as draft.")}>Duplicate</button>
                          {!["COMPLETED", "CANCELLED"].includes(state) && (
                            <button type="button" className="el-btn danger" onClick={() => runAction(() => cancelLifecycleEvent(id), "Event cancelled.")}>Cancel</button>
                          )}
                          <button type="button" className="el-btn secondary" onClick={() => openHistory(ev)}>History</button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
                {events.length === 0 && (
                  <tr><td colSpan={5} style={{ textAlign: "center", color: "#7c7794" }}>No events found.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      ) : tab === "approvals" && isAdmin ? (
        <div className="el-panel">
          <div style={{ marginBottom: 12, display: "flex", gap: 8, alignItems: "center" }}>
            <label htmlFor="el-q-filter" style={{ fontSize: 13, fontWeight: 600 }}>Filter:</label>
            <select id="el-q-filter" value={queueFilter} onChange={(e) => setQueueFilter(e.target.value)} style={{ minHeight: 34, borderRadius: 8, padding: "4px 8px" }}>
              <option value="SUBMITTED">Submitted</option>
              <option value="CHANGES_REQUESTED">Changes Requested</option>
              <option value="APPROVED">Approved</option>
              <option value="REJECTED">Rejected</option>
              <option value="ALL">All</option>
            </select>
          </div>
          <div className="el-table-wrap">
            <table className="el-table">
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Date</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {queue.map((ev) => {
                  const id = ev.id || ev._id;
                  const state = String(ev.lifecycle_status || "DRAFT").toUpperCase();
                  return (
                    <tr key={id}>
                      <td><strong>{ev.name}</strong></td>
                      <td>{ev.event_date || "TBA"}</td>
                      <td><span className={`el-status ${state}`}>{state}</span></td>
                      <td>
                        <div className="el-actions">
                          {state === "SUBMITTED" && (
                            <>
                              <button type="button" className="el-btn" onClick={() => runAction(() => approveLifecycleEvent(id), "Event approved.")}>Approve</button>
                              <button type="button" className="el-btn secondary" onClick={() => handleRequestChanges(id)}>Request Changes</button>
                              <button type="button" className="el-btn danger" onClick={() => handleReject(id)}>Reject</button>
                            </>
                          )}
                          <button type="button" className="el-btn secondary" onClick={() => openHistory(ev)}>History</button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
                {queue.length === 0 && (
                  <tr><td colSpan={4} style={{ textAlign: "center", color: "#7c7794" }}>No events in this queue.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      ) : tab === "categories" && isAdmin ? (
        <div className="el-panel">
          <form onSubmit={handleCreateCategory} className="el-form-row">
            <input
              type="text"
              placeholder="Category name"
              value={catForm.name}
              onChange={(e) => setCatForm((p) => ({ ...p, name: e.target.value }))}
              required
            />
            <input
              type="text"
              placeholder="Description"
              value={catForm.description}
              onChange={(e) => setCatForm((p) => ({ ...p, description: e.target.value }))}
            />
            <input
              type="text"
              placeholder="Icon name (e.g. Tag)"
              value={catForm.icon}
              onChange={(e) => setCatForm((p) => ({ ...p, icon: e.target.value }))}
            />
            <button type="submit" className="el-btn">Add Category</button>
          </form>

          <div className="el-table-wrap">
            <table className="el-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Slug</th>
                  <th>Events</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {categories.map((cat) => (
                  <tr key={cat.id}>
                    <td><strong>{cat.name}</strong></td>
                    <td>{cat.slug}</td>
                    <td>{cat.event_count}</td>
                    <td><span className={`el-status ${cat.is_active ? "APPROVED" : "CANCELLED"}`}>{cat.is_active ? "Active" : "Inactive"}</span></td>
                    <td>
                      <div className="el-actions">
                        <button type="button" className="el-btn secondary" onClick={() => runAction(() => toggleCategoryStatus(cat.id, !cat.is_active), "Category updated.")}>
                          {cat.is_active ? "Deactivate" : "Activate"}
                        </button>
                        <button type="button" className="el-btn danger" onClick={() => runAction(() => deleteCategory(cat.id), "Category deleted.")}>
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {categories.length === 0 && (
                  <tr><td colSpan={5} style={{ textAlign: "center", color: "#7c7794" }}>No categories created yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {historyModal && (
        <div className="mp-modal-backdrop" role="dialog" aria-modal="true" onClick={() => setHistoryModal(null)}>
          <div className="mp-modal" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ marginTop: 0 }}>{historyModal.name} — History ({historyModal.status})</h3>
            {historyModal.history.length === 0 ? (
              <p>No lifecycle transitions recorded yet.</p>
            ) : (
              historyModal.history.map((h, i) => (
                <div key={i} style={{ padding: "8px 0", borderBottom: "1px solid #f0eef7", fontSize: 13 }}>
                  <strong>{h.action}</strong> ({h.from_status} → {h.to_status}) by {h.actor_name || h.actor_role}
                  {h.reason && <div style={{ color: "#625c7d" }}>Note: {h.reason}</div>}
                </div>
              ))
            )}
            <button type="button" className="el-btn secondary" style={{ marginTop: 12 }} onClick={() => setHistoryModal(null)}>
              Close
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
