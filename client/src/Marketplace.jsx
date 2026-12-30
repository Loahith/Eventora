import { useCallback, useEffect, useState } from "react";
import {
  Bookmark,
  CalendarDays,
  Clock3,
  Globe,
  MapPin,
  Search,
  Share2,
  Sparkles,
  Users,
  X,
} from "lucide-react";
import {
  getMarketplaceEventDetail,
  getMarketplaceHighlights,
  searchMarketplaceEvents,
  toggleEventBookmark,
} from "./api";
import "./Marketplace.css";

function formatPrice(event) {
  if (event?.is_free || Number(event?.price || 0) === 0) return "Free";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(Number(event.price));
}

function availabilityLabel(status) {
  if (status === "sold_out") return "Sold out";
  if (status === "limited") return "Limited seats";
  return "Available";
}

function EventCard({ event, onOpen }) {
  return (
    <article className="mp-card">
      <div
        className="mp-card-media"
        style={
          event.image_url
            ? { backgroundImage: `linear-gradient(to top, rgba(27,23,64,0.72), transparent), url(${event.image_url})` }
            : undefined
        }
      >
        <div className="mp-badge-row">
          {event.is_featured && <span className="mp-badge featured">Featured</span>}
          <span className={`mp-badge ${event.availability_status}`}>
            {availabilityLabel(event.availability_status)}
          </span>
          <span className="mp-badge">{event.category}</span>
        </div>
      </div>

      <div className="mp-card-body">
        <h3>{event.name}</h3>
        <div className="mp-meta">
          <CalendarDays size={13} />
          <span>{event.event_date || "Date TBA"}</span>
          <Clock3 size={13} />
          <span>{event.start_time}</span>
        </div>
        <div className="mp-meta">
          {event.event_format === "online" ? <Globe size={13} /> : <MapPin size={13} />}
          <span>{event.venue_name}{event.city ? ` · ${event.city}` : ""}</span>
        </div>
        <div className="mp-meta">
          <Users size={13} />
          <span>
            {event.available_seats !== null
              ? `${event.available_seats} seats left`
              : `${event.registered} registered`}
          </span>
        </div>

        <div className="mp-card-footer">
          <span className="mp-price">{formatPrice(event)}</span>
          <button type="button" className="mp-btn" onClick={() => onOpen(event.id)}>
            View details
          </button>
        </div>
      </div>
    </article>
  );
}

export default function Marketplace({ onRegister }) {
  const [highlights, setHighlights] = useState(null);
  const [events, setEvents] = useState([]);
  const [pagination, setPagination] = useState({ page: 1, page_size: 12, total: 0, total_pages: 1 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [queryInput, setQueryInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [category, setCategory] = useState("");
  const [priceType, setPriceType] = useState("all");
  const [eventFormat, setEventFormat] = useState("all");
  const [availability, setAvailability] = useState("all");
  const [sort, setSort] = useState("date_asc");
  const [page, setPage] = useState(1);

  const [detail, setDetail] = useState(null);
  const [related, setRelated] = useState([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const id = setTimeout(() => {
      setDebouncedQuery(queryInput);
      setPage(1);
    }, 300);
    return () => clearTimeout(id);
  }, [queryInput]);

  useEffect(() => {
    let active = true;
    getMarketplaceHighlights()
      .then((res) => {
        if (active) setHighlights(res);
      })
      .catch(() => {
        // Highlights are optional; search errors are surfaced below.
      });
    return () => {
      active = false;
    };
  }, []);

  const fetchEvents = useCallback(async () => {
    try {
      const res = await searchMarketplaceEvents({
        q: debouncedQuery,
        category,
        price_type: priceType,
        event_format: eventFormat,
        availability,
        sort,
        page,
        page_size: 12,
      });
      setEvents(res?.events || []);
      setPagination(res?.pagination || { page: 1, page_size: 12, total: 0, total_pages: 1 });
      setError("");
    } catch (err) {
      setError(err.message || "Unable to load marketplace events.");
    } finally {
      setLoading(false);
    }
  }, [debouncedQuery, category, priceType, eventFormat, availability, sort, page]);

  useEffect(() => {
    const timer = setTimeout(() => {
      setLoading(true);
      fetchEvents();
    }, 0);
    return () => clearTimeout(timer);
  }, [fetchEvents]);

  async function openDetail(eventId) {
    setDetailLoading(true);
    setNotice("");
    try {
      const res = await getMarketplaceEventDetail(eventId);
      setDetail(res?.event || null);
      setRelated(res?.related_events || []);
    } catch (err) {
      setError(err.message || "Unable to load event details.");
    } finally {
      setDetailLoading(false);
    }
  }

  async function handleBookmark(eventId) {
    try {
      const res = await toggleEventBookmark(eventId);
      setDetail((prev) => (prev ? { ...prev, is_bookmarked: res.bookmarked } : prev));
      setNotice(res.bookmarked ? "Saved to your bookmarks." : "Removed from bookmarks.");
    } catch (err) {
      setNotice(err.message || "Sign in to bookmark events.");
    }
  }

  async function handleShare(ev) {
    const shareText = `${ev.name} — ${ev.event_date} at ${ev.venue_name}`;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(`${shareText} (${window.location.origin})`);
        setNotice("Event link copied to clipboard.");
      }
    } catch {
      setNotice("Could not copy link automatically.");
    }
  }

  const categories = highlights?.categories || [];
  const stats = highlights?.stats || { published_events: 0, active_categories: 0, cities_covered: 0 };

  return (
    <section className="mp-page">
      <header className="mp-hero">
        <div>
          <p className="mp-eyebrow">Public Event Marketplace</p>
          <h2>Discover events worth showing up for</h2>
          <p>
            Browse live, admin-approved events published on Eventora. Real seats, real schedules, no placeholders.
          </p>
        </div>
        <div className="mp-stats-strip">
          <div className="mp-stat-pill">
            <strong>{stats.published_events}</strong>
            <span>Published</span>
          </div>
          <div className="mp-stat-pill">
            <strong>{stats.active_categories}</strong>
            <span>Categories</span>
          </div>
          <div className="mp-stat-pill">
            <strong>{stats.cities_covered}</strong>
            <span>Cities</span>
          </div>
        </div>
      </header>

      {categories.length > 0 && (
        <div className="mp-categories" role="tablist" aria-label="Event categories">
          <button
            type="button"
            className={`mp-chip ${category === "" ? "active" : ""}`}
            onClick={() => {
              setCategory("");
              setPage(1);
            }}
          >
            All Categories
          </button>
          {categories.map((cat) => (
            <button
              key={cat.id}
              type="button"
              className={`mp-chip ${category === cat.slug ? "active" : ""}`}
              onClick={() => {
                setCategory(cat.slug);
                setPage(1);
              }}
            >
              {cat.name}
            </button>
          ))}
        </div>
      )}

      <div className="mp-filter-bar">
        <div className="mp-search-wrap">
          <Search size={16} />
          <input
            type="search"
            value={queryInput}
            onChange={(e) => setQueryInput(e.target.value)}
            placeholder="Search by title, organizer, venue, city..."
            aria-label="Search marketplace events"
          />
        </div>
        <select value={priceType} onChange={(e) => { setPriceType(e.target.value); setPage(1); }} aria-label="Price filter">
          <option value="all">All prices</option>
          <option value="free">Free events</option>
          <option value="paid">Paid events</option>
        </select>
        <select value={eventFormat} onChange={(e) => { setEventFormat(e.target.value); setPage(1); }} aria-label="Format filter">
          <option value="all">All formats</option>
          <option value="in_person">In-person</option>
          <option value="online">Online</option>
          <option value="hybrid">Hybrid</option>
        </select>
        <select value={availability} onChange={(e) => { setAvailability(e.target.value); setPage(1); }} aria-label="Availability filter">
          <option value="all">All availability</option>
          <option value="available">Available</option>
          <option value="limited">Limited seats</option>
          <option value="sold_out">Sold out</option>
        </select>
        <select value={sort} onChange={(e) => { setSort(e.target.value); setPage(1); }} aria-label="Sort events">
          <option value="date_asc">Soonest first</option>
          <option value="date_desc">Latest date</option>
          <option value="popular">Most popular</option>
          <option value="newest">Recently published</option>
          <option value="price_asc">Price: Low to High</option>
          <option value="price_desc">Price: High to Low</option>
        </select>
      </div>

      {!debouncedQuery && !category && (highlights?.featured?.length || 0) > 0 && (
        <>
          <h3 className="mp-section-title">
            <Sparkles size={18} color="#ffb020" /> Featured Events
          </h3>
          <div className="mp-grid">
            {highlights.featured.map((ev) => (
              <EventCard key={`feat-${ev.id}`} event={ev} onOpen={openDetail} />
            ))}
          </div>
        </>
      )}

      <h3 className="mp-section-title">
        All Events ({pagination.total})
      </h3>

      {error ? (
        <div className="mp-error" role="alert">
          <p>{error}</p>
          <button type="button" className="mp-btn" onClick={fetchEvents}>Retry</button>
        </div>
      ) : loading ? (
        <div className="mp-empty" role="status">Loading published events...</div>
      ) : events.length === 0 ? (
        <div className="mp-empty">
          No published events match your current filters.
        </div>
      ) : (
        <>
          <div className="mp-grid">
            {events.map((ev) => (
              <EventCard key={ev.id} event={ev} onOpen={openDetail} />
            ))}
          </div>

          {pagination.total_pages > 1 && (
            <div className="mp-pagination">
              <button
                type="button"
                className="mp-btn ghost"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                Previous
              </button>
              <span>
                Page {pagination.page} of {pagination.total_pages}
              </span>
              <button
                type="button"
                className="mp-btn ghost"
                disabled={page >= pagination.total_pages}
                onClick={() => setPage((p) => Math.min(pagination.total_pages, p + 1))}
              >
                Next
              </button>
            </div>
          )}
        </>
      )}

      {(detail || detailLoading) && (
        <div className="mp-modal-backdrop" role="dialog" aria-modal="true" onClick={() => setDetail(null)}>
          <div className="mp-modal" onClick={(e) => e.stopPropagation()}>
            {detailLoading ? (
              <p>Loading event details...</p>
            ) : detail && (
              <>
                <div className="mp-modal-head">
                  <div>
                    <p className="mp-eyebrow">{detail.category} · {detail.event_format.replace("_", " ")}</p>
                    <h2 style={{ margin: "4px 0" }}>{detail.name}</h2>
                    <span className="mp-meta">Hosted by {detail.organizer?.name}</span>
                  </div>
                  <button type="button" className="mp-btn ghost" onClick={() => setDetail(null)} aria-label="Close">
                    <X size={16} />
                  </button>
                </div>

                {notice && <div className="mp-info-box" style={{ marginBottom: 10 }}>{notice}</div>}

                <p>{detail.description || detail.short_description || "No description provided."}</p>

                <div className="mp-modal-grid">
                  <div className="mp-info-box">
                    <strong>Date & Time</strong>
                    {detail.event_date} · {detail.start_time} – {detail.end_time}
                  </div>
                  <div className="mp-info-box">
                    <strong>Venue & Location</strong>
                    {detail.venue_name}{detail.location ? `, ${detail.location}` : ""}
                  </div>
                  <div className="mp-info-box">
                    <strong>Price</strong>
                    {formatPrice(detail)}
                  </div>
                  <div className="mp-info-box">
                    <strong>Availability</strong>
                    {detail.available_seats !== null
                      ? `${detail.available_seats} of ${detail.capacity} seats left`
                      : `${detail.registered} registered`}
                  </div>
                </div>

                {detail.registration_deadline && (
                  <p className="mp-meta">Registration deadline: {detail.registration_deadline}</p>
                )}

                {Array.isArray(detail.agenda) && detail.agenda.length > 0 && (
                  <div style={{ marginTop: 14 }}>
                    <h4>Event Agenda</h4>
                    {detail.agenda.map((item, idx) => (
                      <div key={idx} className="mp-agenda-item">
                        <strong>{item.time || item.slot || `Session ${idx + 1}`}</strong> — {item.title || item.description}
                      </div>
                    ))}
                  </div>
                )}

                {detail.terms_conditions && (
                  <div style={{ marginTop: 14 }}>
                    <h4>Terms & Conditions</h4>
                    <p className="mp-meta">{detail.terms_conditions}</p>
                  </div>
                )}

                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 16 }}>
                  <button
                    type="button"
                    className="mp-btn"
                    disabled={detail.availability_status === "sold_out"}
                    onClick={() => onRegister?.(detail)}
                  >
                    {detail.availability_status === "sold_out" ? "Sold Out" : "Register Now"}
                  </button>
                  <button type="button" className="mp-btn ghost" onClick={() => handleBookmark(detail.id)}>
                    <Bookmark size={14} /> {detail.is_bookmarked ? "Bookmarked" : "Bookmark"}
                  </button>
                  <button type="button" className="mp-btn ghost" onClick={() => handleShare(detail)}>
                    <Share2 size={14} /> Share
                  </button>
                </div>

                {related.length > 0 && (
                  <div style={{ marginTop: 20 }}>
                    <h4>Related Events</h4>
                    <div className="mp-grid">
                      {related.map((rel) => (
                        <EventCard key={rel.id} event={rel} onOpen={openDetail} />
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
