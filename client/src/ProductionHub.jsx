import { useCallback, useEffect, useState } from "react";
import {
  askEventoraAssistant,
  changeAccountPassword,
  getAccountProfile,
  getAdminIntegrationsHealth,
  getAdminUsers,
  getAnalyticsOverview,
  updateAccountProfile,
  updateAdminUserRole,
} from "./api";
import "./ProductionHub.css";

function isAdminUser(user) {
  const r = String(user?.role || "").trim().toLowerCase();
  return r === "admin" || r === "administrator";
}

export default function ProductionHub({ user }) {
  const isAdmin = isAdminUser(user);
  const [tab, setTab] = useState("analytics");
  const [analytics, setAnalytics] = useState(null);
  const [profile, setProfile] = useState(null);
  const [users, setUsers] = useState([]);
  const [integrations, setIntegrations] = useState(null);
  const [prompt, setPrompt] = useState("");
  const [reply, setReply] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pwForm, setPwForm] = useState({ current: "", next: "" });

  const loadData = useCallback(async () => {
    setError("");
    try {
      const [an, prof] = await Promise.all([
        getAnalyticsOverview(),
        getAccountProfile(),
      ]);
      setAnalytics(an);
      setProfile(prof?.profile || null);
      if (isAdmin) {
        const [uRes, iRes] = await Promise.all([
          getAdminUsers(),
          getAdminIntegrationsHealth(),
        ]);
        setUsers(uRes?.users || []);
        setIntegrations(iRes?.integrations || null);
      }
    } catch (err) {
      setError(err.message || "Unable to load hub data.");
    }
  }, [isAdmin]);

  useEffect(() => {
    const t = setTimeout(() => {
      loadData();
    }, 0);
    return () => clearTimeout(t);
  }, [loadData]);

  async function handleAsk(e) {
    e.preventDefault();
    if (!prompt.trim()) return;
    setError("");
    try {
      const res = await askEventoraAssistant(prompt.trim());
      setReply(res);
    } catch (err) {
      setError(err.message || "Assistant request failed.");
    }
  }

  async function handleSaveProfile(e) {
    e.preventDefault();
    if (!profile) return;
    setError("");
    setNotice("");
    try {
      const res = await updateAccountProfile({
        name: profile.name,
        phone: profile.phone || "",
      });
      setProfile(res.profile);
      setNotice("Profile updated.");
    } catch (err) {
      setError(err.message || "Unable to update profile.");
    }
  }

  async function handleChangePassword(e) {
    e.preventDefault();
    setError("");
    setNotice("");
    try {
      await changeAccountPassword(pwForm.current, pwForm.next);
      setPwForm({ current: "", next: "" });
      setNotice("Password updated successfully.");
    } catch (err) {
      setError(err.message || "Unable to change password.");
    }
  }

  async function handleRoleChange(userId, nextRole) {
    setError("");
    setNotice("");
    try {
      await updateAdminUserRole(userId, nextRole);
      setNotice("User role updated.");
      await loadData();
    } catch (err) {
      setError(err.message || "Unable to update user role.");
    }
  }

  const metrics = analytics?.metrics || {};

  return (
    <section className="ph-page">
      <header className="ph-header">
        <h2>Analytics, Assistant & Account</h2>
        <p style={{ margin: 0, color: "#625c7d", fontSize: 13 }}>
          Real MongoDB analytics, authorized database-grounded assistant, profile management & admin controls.
        </p>
      </header>

      {error && <div className="ph-alert error" role="alert">{error}</div>}
      {notice && <div className="ph-alert ok" role="status">{notice}</div>}

      <div className="ph-tabs">
        <button type="button" className={`ph-tab ${tab === "analytics" ? "active" : ""}`} onClick={() => setTab("analytics")}>Analytics</button>
        <button type="button" className={`ph-tab ${tab === "assistant" ? "active" : ""}`} onClick={() => setTab("assistant")}>Eventora Assistant</button>
        <button type="button" className={`ph-tab ${tab === "account" ? "active" : ""}`} onClick={() => setTab("account")}>My Account</button>
        {isAdmin && (
          <button type="button" className={`ph-tab ${tab === "admin" ? "active" : ""}`} onClick={() => setTab("admin")}>Admin Control</button>
        )}
      </div>

      {tab === "analytics" && (
        <div className="ph-stats">
          {Object.entries(metrics).map(([k, v]) => (
            <div key={k} className="ph-stat">
              <strong>{String(v)}</strong>
              <span>{k.replaceAll("_", " ")}</span>
            </div>
          ))}
        </div>
      )}

      {tab === "assistant" && (
        <div className="ph-panel">
          <form onSubmit={handleAsk} className="ph-form">
            <input
              type="text"
              placeholder="Ask about summary, feedback, incidents, or checklist..."
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              required
            />
            <button type="submit" className="ph-btn">Ask Assistant</button>
          </form>
          {reply && (
            <div style={{ background: "#f5f4fb", padding: 14, borderRadius: 10, fontSize: 13 }}>
              <p style={{ margin: "0 0 6px" }}>{reply.reply}</p>
              <small style={{ color: "#625c7d" }}>Source: {reply.source} · {String(reply.generated_at || "").slice(0, 19)}</small>
            </div>
          )}
        </div>
      )}

      {tab === "account" && profile && (
        <>
          <div className="ph-panel">
            <h4 style={{ marginTop: 0 }}>Profile Details</h4>
            <form onSubmit={handleSaveProfile} className="ph-form">
              <input value={profile.name || ""} onChange={(e) => setProfile((p) => ({ ...p, name: e.target.value }))} placeholder="Full name" required />
              <input value={profile.phone || ""} onChange={(e) => setProfile((p) => ({ ...p, phone: e.target.value }))} placeholder="Phone" />
              <button type="submit" className="ph-btn">Save Profile</button>
            </form>
          </div>
          <div className="ph-panel">
            <h4 style={{ marginTop: 0 }}>Change Password</h4>
            <form onSubmit={handleChangePassword} className="ph-form">
              <input type="password" value={pwForm.current} onChange={(e) => setPwForm((p) => ({ ...p, current: e.target.value }))} placeholder="Current password" required />
              <input type="password" value={pwForm.next} onChange={(e) => setPwForm((p) => ({ ...p, next: e.target.value }))} placeholder="New password (min 8 chars)" minLength={8} required />
              <button type="submit" className="ph-btn">Update Password</button>
            </form>
          </div>
        </>
      )}

      {tab === "admin" && isAdmin && (
        <>
          {integrations && (
            <div className="ph-panel">
              <h4 style={{ marginTop: 0 }}>Integration Health</h4>
              <div className="ph-stats" style={{ marginBottom: 0 }}>
                {Object.entries(integrations).map(([name, info]) => {
                  const ok = info.connected ?? info.running ?? info.configured;
                  return (
                    <div key={name} className="ph-stat">
                      <span className={`ph-badge ${ok ? "ok" : "warn"}`}>{ok ? "Ready" : "Not configured"}</span>
                      <span style={{ display: "block", marginTop: 6 }}>{name.replaceAll("_", " ")}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
          <div className="ph-panel">
            <h4 style={{ marginTop: 0 }}>User Management ({users.length})</h4>
            <div className="ph-table-wrap">
              <table className="ph-table">
                <thead><tr><th>Name</th><th>Email</th><th>Role</th></tr></thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td><strong>{u.name}</strong></td>
                      <td>{u.email}</td>
                      <td>
                        <select value={u.role} onChange={(e) => handleRoleChange(u.id, e.target.value)} style={{ minHeight: 32, borderRadius: 8 }}>
                          <option value="Admin">Admin</option>
                          <option value="Organizer">Organizer</option>
                          <option value="Vendor">Vendor</option>
                          <option value="Attendee">Attendee</option>
                        </select>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
