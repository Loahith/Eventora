/* Eventora — Real WebP 2.5D/3D SaaS Dashboard Illustrations */

export function DashboardIllustration({
  src,
  alt,
  width = 76,
  height = 76,
  objectFit = "contain",
  className = "evp-stat-illus-img",
}) {
  return (
    <img
      src={src}
      alt={alt}
      width={width}
      height={height}
      loading="lazy"
      decoding="async"
      className={className}
      style={{ objectFit }}
    />
  );
}

const STAT_IMAGE_MAP = [
  { match: "upcoming", src: "/images/dashboard/upcoming-events.webp", alt: "Upcoming events calendar illustration" },
  { match: "completed", src: "/images/dashboard/completed-events.webp", alt: "Completed events flag illustration" },
  { match: "attendee", src: "/images/dashboard/registered-attendees.webp", alt: "Registered attendees illustration" },
  { match: "registered", src: "/images/dashboard/registered-attendees.webp", alt: "Registered attendees illustration" },
  { match: "sponsor", src: "/images/dashboard/sponsorship-revenue.webp", alt: "Sponsorship revenue trophy illustration" },
  { match: "remaining", src: "/images/dashboard/remaining-budget.webp", alt: "Remaining budget growth chart illustration" },
  { match: "budget", src: "/images/dashboard/event-budget.webp", alt: "Event budget coins and calculator illustration" },
  { match: "pending", src: "/images/dashboard/pending-expenses.webp", alt: "Pending expenses clock and documents illustration" },
  { match: "approved", src: "/images/dashboard/approved-expenses.webp", alt: "Approved expenses stamp illustration" },
  { match: "expense", src: "/images/dashboard/actual-expenses.webp", alt: "Actual expenses receipt illustration" },
];

export function HeroConferenceIllustration() {
  return (
    <DashboardIllustration
      src="/images/dashboard/event-conference-banner.webp"
      alt="Conference stage and event lighting banner"
      width={460}
      height={140}
      objectFit="cover"
      className="evp-hero-banner-img"
    />
  );
}

export function EmptyEventsIllustration() {
  return (
    <DashboardIllustration
      src="/images/dashboard/empty-events.webp"
      alt="No upcoming events calendar illustration"
      width={120}
      height={120}
      objectFit="contain"
      className="evp-empty-illus-img"
    />
  );
}

export function StatIllustration({ label }) {
  const key = String(label || "").toLowerCase();
  const matched = STAT_IMAGE_MAP.find((item) => key.includes(item.match)) || {
    src: "/images/dashboard/event-calendar.webp",
    alt: "Event calendar illustration",
  };

  return (
    <DashboardIllustration
      src={matched.src}
      alt={matched.alt}
      width={76}
      height={76}
      objectFit="contain"
      className="evp-stat-illus-img"
    />
  );
}
