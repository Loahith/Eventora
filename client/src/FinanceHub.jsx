import { useCallback, useEffect, useState } from "react";
import {
  getFinanceOverview,
  getFinancialAuditLogs,
  getMyVendorBookings,
  respondVendorQuotation,
  transitionVendorBooking,
} from "./api";
import "./FinanceHub.css";

function isAdminUser(user) {
  const r = String(user?.role || "").trim().toLowerCase();
  return r === "admin" || r === "administrator";
}

export default function FinanceHub({ user }) {
  const isAdmin = isAdminUser(user);
  const [tab, setTab] = useState("overview");
  const [overview, setOverview] = useState(null);
  const [bookings, setBookings] = useState([]);
  const [auditLogs, setAuditLogs] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const loadData = useCallback(async () => {
    setError("");
    try {
      const [ov, bk] = await Promise.all([
        getFinanceOverview(),
        getMyVendorBookings(),
      ]);
      setOverview(ov);
      setBookings(bk?.bookings || []);
      if (isAdmin) {
        const logs = await getFinancialAuditLogs(50);
        setAuditLogs(logs?.logs || []);
      }
    } catch (err) {
      setError(err.message || "Unable to load financial overview.");
    } finally {
      setLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    const t = setTimeout(() => {
      setLoading(true);
      loadData();
    }, 0);
    return () => clearTimeout(t);
  }, [loadData]);

  async function runBookingAction(fn) {
    setError("");
    try {
      await fn();
      await loadData();
    } catch (err) {
      setError(err.message || "Action failed.");
    }
  }

  return (
    <section className="fh-page">
      <header className="fh-header">
        <h2>Financial Overview & Vendor Bookings</h2>
        <p style={{ margin: "4px 0 0", color: "#625c7d", fontSize: 13 }}>
          Exact Decimal financial totals from MongoDB — pending revenue is never counted as collected.
        </p>
      </header>

      {error && <div className="fh-alert" role="alert">{error}</div>}

      <div className="fh-tabs">
        <button type="button" className={`fh-tab ${tab === "overview" ? "active" : ""}`} onClick={() => setTab("overview")}>
          Financial Summary
        </button>
        <button type="button" className={`fh-tab ${tab === "bookings" ? "active" : ""}`} onClick={() => setTab("bookings")}>
          Vendor Bookings ({bookings.length})
        </button>
        {isAdmin && (
          <button type="button" className={`fh-tab ${tab === "audit" ? "active" : ""}`} onClick={() => setTab("audit")}>
            Audit Logs ({auditLogs.length})
          </button>
        )}
      </div>

      {loading ? (
        <div className="fh-panel">Loading financial data...</div>
      ) : tab === "overview" && overview ? (
        <>
          <div className="fh-stats">
            <div className="fh-stat"><strong>₹{overview.gross_revenue}</strong><span>Gross Revenue</span></div>
            <div className="fh-stat"><strong>₹{overview.net_revenue}</strong><span>Net Revenue</span></div>
            <div className="fh-stat"><strong>₹{overview.pending_revenue}</strong><span>Pending Revenue</span></div>
            <div className="fh-stat"><strong>₹{overview.refunded_total}</strong><span>Refunded Total</span></div>
            <div className="fh-stat"><strong>₹{overview.actual_expenses}</strong><span>Actual Expenses</span></div>
            <div className="fh-stat"><strong>₹{overview.vendor_commitments}</strong><span>Vendor Commitments</span></div>
            <div className="fh-stat"><strong>₹{overview.net_balance}</strong><span>Net Balance</span></div>
            <div className="fh-stat"><strong>{overview.budget_utilization_percent}%</strong><span>Budget Utilization</span></div>
          </div>

          <div className="fh-panel">
            <h4 style={{ marginTop: 0 }}>Expense Category Breakdown</h4>
            {Object.keys(overview.expense_by_category || {}).length === 0 ? (
              <p style={{ color: "#7c7794" }}>No approved expenses recorded yet.</p>
            ) : (
              <div className="fh-table-wrap">
                <table className="fh-table">
                  <thead><tr><th>Category</th><th>Actual Spent ({overview.currency})</th></tr></thead>
                  <tbody>
                    {Object.entries(overview.expense_by_category).map(([cat, amt]) => (
                      <tr key={cat}><td>{cat}</td><td>₹{amt}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      ) : tab === "bookings" ? (
        <div className="fh-panel">
          <div className="fh-table-wrap">
            <table className="fh-table">
              <thead><tr><th>Vendor</th><th>Event</th><th>Date</th><th>Quoted</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>
                {bookings.map((b) => (
                  <tr key={b.id}>
                    <td><strong>{b.vendor_name}</strong></td>
                    <td>{b.event_name}</td>
                    <td>{b.event_date || "TBA"}</td>
                    <td>₹{b.quoted_amount}</td>
                    <td><span className="fh-badge">{b.status}</span></td>
                    <td style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {b.status === "QUOTATION_SENT" && (
                        <>
                          <button type="button" className="fh-btn" onClick={() => runBookingAction(() => respondVendorQuotation(b.id, "ACCEPT"))}>Accept</button>
                          <button type="button" className="fh-btn secondary" onClick={() => runBookingAction(() => respondVendorQuotation(b.id, "REJECT"))}>Reject</button>
                        </>
                      )}
                      {b.status === "ACCEPTED" && (
                        <button type="button" className="fh-btn" onClick={() => runBookingAction(() => transitionVendorBooking(b.id, "CONFIRMED"))}>Confirm</button>
                      )}
                      {b.status === "CONFIRMED" && (
                        <button type="button" className="fh-btn secondary" onClick={() => runBookingAction(() => transitionVendorBooking(b.id, "COMPLETED"))}>Complete</button>
                      )}
                    </td>
                  </tr>
                ))}
                {bookings.length === 0 && (
                  <tr><td colSpan={6} style={{ textAlign: "center", color: "#7c7794" }}>No vendor bookings yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      ) : tab === "audit" && isAdmin ? (
        <div className="fh-panel">
          <div className="fh-table-wrap">
            <table className="fh-table">
              <thead><tr><th>Action</th><th>Target</th><th>Role</th><th>Timestamp</th></tr></thead>
              <tbody>
                {auditLogs.map((l) => (
                  <tr key={l.id}>
                    <td><strong>{l.action}</strong></td>
                    <td>{l.target_type} ({l.target_id})</td>
                    <td>{l.actor_role}</td>
                    <td>{String(l.created_at || "").slice(0, 19)}</td>
                  </tr>
                ))}
                {auditLogs.length === 0 && (
                  <tr><td colSpan={4} style={{ textAlign: "center", color: "#7c7794" }}>No audit records yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </section>
  );
}
