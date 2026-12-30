import { useCallback, useEffect, useState } from "react";
import {
  acceptWaitlistOffer,
  createTicketType,
  deleteTicketType,
  expireWaitlistOffers,
  getEvents,
  getEventWaitlist,
  getMyPayments,
  getMyRefunds,
  getMyWaitlist,
  getPaymentConfig,
  getTicketTypesForEvent,
  leaveWaitlist,
  promoteNextWaitlisted,
  requestPaymentRefund,
  toggleTicketTypeStatus,
} from "./api";
import "./TicketHub.css";

function isManagerRole(user) {
  const r = String(user?.role || "").trim().toLowerCase();
  return r === "admin" || r === "administrator" || r === "organizer";
}

export default function TicketHub({ user }) {
  const manager = isManagerRole(user);
  const [tab, setTab] = useState(manager ? "ticket-types" : "waitlist");
  const [events, setEvents] = useState([]);
  const [selectedEventId, setSelectedEventId] = useState("");
  const [ticketTypes, setTicketTypes] = useState([]);
  const [waitlist, setWaitlist] = useState([]);
  const [myWaitlist, setMyWaitlist] = useState([]);
  const [payments, setPayments] = useState([]);
  const [refunds, setRefunds] = useState([]);
  const [paymentConfig, setPaymentConfig] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [ttForm, setTtForm] = useState({
    name: "",
    price: "0",
    total_quantity: "50",
    min_quantity: "1",
    max_quantity: "5",
    is_refundable: false,
  });

  const loadBase = useCallback(async () => {
    try {
      const [cfgRes, myW, myP, myR] = await Promise.all([
        getPaymentConfig(),
        getMyWaitlist(),
        getMyPayments(),
        getMyRefunds(),
      ]);
      setPaymentConfig(cfgRes);
      setMyWaitlist(myW?.entries || []);
      setPayments(myP?.payments || []);
      setRefunds(myR?.refunds || []);

      if (manager) {
        const evRes = await getEvents();
        const list = Array.isArray(evRes) ? evRes : evRes?.events || [];
        setEvents(list);
        if (list.length > 0 && !selectedEventId) {
          setSelectedEventId(list[0].id || list[0]._id || "");
        }
      }
    } catch (err) {
      setError(err.message || "Unable to load ticketing data.");
    }
  }, [manager, selectedEventId]);

  const loadEventData = useCallback(async (eventId) => {
    if (!eventId || !manager) return;
    try {
      const [ttRes, wlRes] = await Promise.all([
        getTicketTypesForEvent(eventId, true),
        getEventWaitlist(eventId),
      ]);
      setTicketTypes(ttRes?.ticket_types || []);
      setWaitlist(wlRes?.entries || []);
    } catch (err) {
      setError(err.message || "Unable to load event ticket details.");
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
      loadEventData(selectedEventId);
    }, 0);
    return () => clearTimeout(t);
  }, [selectedEventId, loadEventData]);

  async function runAction(fn, msg) {
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(msg);
      await loadBase();
      if (selectedEventId) await loadEventData(selectedEventId);
    } catch (err) {
      setError(err.message || "Action failed.");
    }
  }

  async function handleCreateTicketType(e) {
    e.preventDefault();
    if (!selectedEventId) return;
    await runAction(async () => {
      await createTicketType({
        event_id: selectedEventId,
        name: ttForm.name,
        price: Number(ttForm.price) || 0,
        total_quantity: Number(ttForm.total_quantity) || 1,
        min_quantity: Number(ttForm.min_quantity) || 1,
        max_quantity: Number(ttForm.max_quantity) || 5,
        is_refundable: Boolean(ttForm.is_refundable),
      });
      setTtForm({ name: "", price: "0", total_quantity: "50", min_quantity: "1", max_quantity: "5", is_refundable: false });
    }, "Ticket type created.");
  }

  async function handleRefund(paymentId) {
    const reason = window.prompt("Enter refund reason:");
    if (!reason || reason.trim().length < 3) return;
    await runAction(() => requestPaymentRefund(paymentId, reason.trim()), "Refund request submitted.");
  }

  return (
    <section className="th-page">
      <header className="th-header">
        <div>
          <h2>Ticketing, Waitlist & Payments</h2>
          <p style={{ margin: "4px 0 0", color: "#625c7d", fontSize: 13 }}>
            Atomic ticket inventory, queue-ordered waitlists, and Razorpay-ready payments
          </p>
        </div>
      </header>

      {error && <div className="th-alert error" role="alert">{error}</div>}
      {notice && <div className="th-alert ok" role="status">{notice}</div>}
      {paymentConfig && !paymentConfig.configured && (
        <div className="th-alert info" role="status">
          <strong>Payment provider not configured:</strong> {paymentConfig.message}
        </div>
      )}

      <div className="th-tabs">
        {manager && (
          <>
            <button type="button" className={`th-tab ${tab === "ticket-types" ? "active" : ""}`} onClick={() => setTab("ticket-types")}>
              Ticket Types
            </button>
            <button type="button" className={`th-tab ${tab === "event-waitlist" ? "active" : ""}`} onClick={() => setTab("event-waitlist")}>
              Event Waitlist
            </button>
          </>
        )}
        <button type="button" className={`th-tab ${tab === "waitlist" ? "active" : ""}`} onClick={() => setTab("waitlist")}>
          My Waitlist ({myWaitlist.length})
        </button>
        <button type="button" className={`th-tab ${tab === "payments" ? "active" : ""}`} onClick={() => setTab("payments")}>
          Payments & Refunds ({payments.length})
        </button>
      </div>

      {manager && (tab === "ticket-types" || tab === "event-waitlist") && (
        <div className="th-panel" style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <label htmlFor="th-event-select" style={{ fontWeight: 600, fontSize: 13 }}>Event:</label>
          <select
            id="th-event-select"
            className="th-select"
            value={selectedEventId}
            onChange={(e) => setSelectedEventId(e.target.value)}
          >
            {events.map((ev) => (
              <option key={ev.id || ev._id} value={ev.id || ev._id}>
                {ev.name}
              </option>
            ))}
          </select>
        </div>
      )}

      {tab === "ticket-types" && manager && (
        <div className="th-panel">
          <form onSubmit={handleCreateTicketType} className="th-form-grid">
            <input
              type="text"
              placeholder="Ticket name (e.g. VIP)"
              value={ttForm.name}
              onChange={(e) => setTtForm((p) => ({ ...p, name: e.target.value }))}
              required
            />
            <input
              type="number"
              min="0"
              placeholder="Price (INR)"
              value={ttForm.price}
              onChange={(e) => setTtForm((p) => ({ ...p, price: e.target.value }))}
            />
            <input
              type="number"
              min="1"
              placeholder="Total quantity"
              value={ttForm.total_quantity}
              onChange={(e) => setTtForm((p) => ({ ...p, total_quantity: e.target.value }))}
              required
            />
            <button type="submit" className="th-btn">Add Ticket Type</button>
          </form>

          <div className="th-table-wrap">
            <table className="th-table">
              <thead>
                <tr><th>Name</th><th>Price</th><th>Sold / Total</th><th>Available</th><th>Status</th><th>Actions</th></tr>
              </thead>
              <tbody>
                {ticketTypes.map((tt) => (
                  <tr key={tt.id}>
                    <td><strong>{tt.name}</strong></td>
                    <td>{tt.is_free ? "Free" : `₹${tt.price}`}</td>
                    <td>{tt.sold_quantity} / {tt.total_quantity}</td>
                    <td>{tt.available_quantity}</td>
                    <td><span className={`th-badge ${tt.is_active ? "active" : "inactive"}`}>{tt.is_active ? "Active" : "Inactive"}</span></td>
                    <td style={{ display: "flex", gap: 6 }}>
                      <button type="button" className="th-btn secondary" onClick={() => runAction(() => toggleTicketTypeStatus(tt.id, !tt.is_active), "Status updated.")}>
                        {tt.is_active ? "Deactivate" : "Activate"}
                      </button>
                      <button type="button" className="th-btn danger" onClick={() => runAction(() => deleteTicketType(tt.id), "Ticket type deleted.")}>
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
                {ticketTypes.length === 0 && (
                  <tr><td colSpan={6} style={{ textAlign: "center", color: "#7c7794" }}>No ticket types configured for this event.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "event-waitlist" && manager && (
        <div className="th-panel">
          <div style={{ display: "flex", gap: 8, marginBottom: 12, flexWrap: "wrap" }}>
            <button type="button" className="th-btn" onClick={() => runAction(() => promoteNextWaitlisted(selectedEventId, 24), "Next attendee promoted with 24h offer.")}>
              Promote Next Attendee
            </button>
            <button type="button" className="th-btn secondary" onClick={() => runAction(() => expireWaitlistOffers(selectedEventId, true), "Expired overdue offers.")}>
              Expire Overdue Offers
            </button>
          </div>
          <div className="th-table-wrap">
            <table className="th-table">
              <thead><tr><th>#</th><th>Attendee</th><th>Email</th><th>Qty</th><th>Status</th><th>Expires</th></tr></thead>
              <tbody>
                {waitlist.map((w) => (
                  <tr key={w.id}>
                    <td>{w.position}</td>
                    <td>{w.user_name || "Attendee"}</td>
                    <td>{w.user_email}</td>
                    <td>{w.quantity}</td>
                    <td><span className={`th-badge ${w.status}`}>{w.status}</span></td>
                    <td>{w.offer_expires_at ? String(w.offer_expires_at).slice(0, 16) : "—"}</td>
                  </tr>
                ))}
                {waitlist.length === 0 && (
                  <tr><td colSpan={6} style={{ textAlign: "center", color: "#7c7794" }}>Waitlist is empty.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "waitlist" && (
        <div className="th-panel">
          <div className="th-table-wrap">
            <table className="th-table">
              <thead><tr><th>Event</th><th>Position</th><th>Status</th><th>Offer Expires</th><th>Actions</th></tr></thead>
              <tbody>
                {myWaitlist.map((w) => (
                  <tr key={w.id}>
                    <td><strong>{w.event_name}</strong></td>
                    <td>#{w.position}</td>
                    <td><span className={`th-badge ${w.status}`}>{w.status}</span></td>
                    <td>{w.offer_expires_at ? String(w.offer_expires_at).slice(0, 16) : "—"}</td>
                    <td style={{ display: "flex", gap: 6 }}>
                      {w.status === "OFFERED" && (
                        <button type="button" className="th-btn" onClick={() => runAction(() => acceptWaitlistOffer(w.id), "Waitlist offer accepted.")}>
                          Accept Offer
                        </button>
                      )}
                      {["WAITING", "OFFERED"].includes(w.status) && (
                        <button type="button" className="th-btn secondary" onClick={() => runAction(() => leaveWaitlist(w.id), "Removed from waitlist.")}>
                          Leave
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {myWaitlist.length === 0 && (
                  <tr><td colSpan={5} style={{ textAlign: "center", color: "#7c7794" }}>You are not on any waitlists.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "payments" && (
        <div className="th-panel">
          <h4 style={{ marginTop: 0 }}>Payment History</h4>
          <div className="th-table-wrap" style={{ marginBottom: 18 }}>
            <table className="th-table">
              <thead><tr><th>Order ID</th><th>Amount</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>
                {payments.map((p) => (
                  <tr key={p.id}>
                    <td><strong>{p.order_id}</strong></td>
                    <td>₹{p.amount}</td>
                    <td><span className={`th-badge ${p.status}`}>{p.status}</span></td>
                    <td>
                      {p.status === "VERIFIED" && (
                        <button type="button" className="th-btn secondary" onClick={() => handleRefund(p.id)}>
                          Request Refund
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {payments.length === 0 && (
                  <tr><td colSpan={4} style={{ textAlign: "center", color: "#7c7794" }}>No payment orders yet.</td></tr>
                )}
              </tbody>
            </table>
          </div>

          <h4>Refund Requests</h4>
          <div className="th-table-wrap">
            <table className="th-table">
              <thead><tr><th>Payment</th><th>Amount</th><th>Reason</th><th>Status</th></tr></thead>
              <tbody>
                {refunds.map((r) => (
                  <tr key={r.id}>
                    <td>{r.payment_id}</td>
                    <td>₹{r.amount}</td>
                    <td>{r.reason}</td>
                    <td><span className={`th-badge ${r.status}`}>{r.status}</span></td>
                  </tr>
                ))}
                {refunds.length === 0 && (
                  <tr><td colSpan={4} style={{ textAlign: "center", color: "#7c7794" }}>No refund requests.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
