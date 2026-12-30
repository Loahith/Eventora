
// =========================================================
// Eventora API Configuration
// React + Vite frontend → FastAPI + MongoDB backend
// File: client/src/api.js
// =========================================================

export const API_BASE_URL = (
  import.meta.env.VITE_API_URL ||
  (import.meta.env.DEV
    ? "http://127.0.0.1:8000/api"
    : "https://event-sphere-i5hb.onrender.com/api")
).replace(/\/+$/, "");

// =========================================================
// AUTHENTICATION HELPERS
// =========================================================

export function getAuthToken() {
  return (
    localStorage.getItem("token") ||
    localStorage.getItem("access_token") ||
    sessionStorage.getItem("token") ||
    sessionStorage.getItem("access_token")
  );
}

function getErrorMessage(data, status) {
  if (typeof data?.detail === "string") {
    return data.detail;
  }

  if (Array.isArray(data?.detail)) {
    return data.detail
      .map((item) => {
        const field = Array.isArray(item.loc)
          ? item.loc[item.loc.length - 1]
          : "";

        const message = item.msg || "Invalid input";

        return field && field !== "body"
          ? `${field}: ${message}`
          : message;
      })
      .join(", ");
  }

  return (
    data?.message ||
    data?.error ||
    `Request failed (${status}).`
  );
}

// =========================================================
// COMMON API REQUEST HANDLER
// =========================================================

export async function apiRequest(endpoint, options = {}) {
  const normalizedEndpoint = endpoint.startsWith("/")
    ? endpoint
    : `/${endpoint}`;

  const url = `${API_BASE_URL}${normalizedEndpoint}`;

  const headers = new Headers(options.headers || {});
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  const token = getAuthToken();

  // Public authentication endpoints must not receive
  // an old or stale Authorization token.
  const isPublicAuthRequest = [
    "/auth/login",
    "/auth/admin/login",
    "/auth/register",
  ].includes(normalizedEndpoint);

  const isFormData =
    typeof FormData !== "undefined" &&
    options.body instanceof FormData;

  // Set JSON content type only for non-FormData bodies.
  if (
    options.body !== undefined &&
    options.body !== null &&
    !isFormData &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }

  // Attach authentication token to protected requests.
  if (
    token &&
    !isPublicAuthRequest &&
    !headers.has("Authorization")
  ) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const {
    timeoutMs = 30000,
    signal: externalSignal,
    ...fetchOptions
  } = options;

  const controller = new AbortController();

  let timedOut = false;

  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const abortFromExternalSignal = () => {
    controller.abort();
  };

  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener(
        "abort",
        abortFromExternalSignal,
        { once: true }
      );
    }
  }

  try {
    const response = await fetch(url, {
      ...fetchOptions,
      headers,
      signal: controller.signal,
    });

    const contentType =
      response.headers.get("content-type") || "";

    let data = {};

    if (contentType.includes("application/json")) {
      data = await response.json().catch(() => ({}));
    } else if (response.status !== 204) {
      const responseText = await response
        .text()
        .catch(() => "");

      data = responseText
        ? { message: responseText }
        : {};
    }

    if (!response.ok) {
      const message = getErrorMessage(
        data,
        response.status
      );

      // Failed public login/signup attempts must not
      // terminate an existing user's session.
      if (
        response.status === 401 &&
        !isPublicAuthRequest
      ) {
        logoutUser();

        if (typeof window !== "undefined") {
          window.dispatchEvent(
            new Event("auth:logout")
          );
        }
      }

      throw new Error(message);
    }

    return data;
  } catch (error) {
    if (error.name === "AbortError") {
      if (timedOut) {
        throw new Error(
          `Request timed out after ${timeoutMs / 1000} seconds. Check the FastAPI server and backend connection.`,
          { cause: error }
        );
      }

      throw error;
    }

    if (error instanceof TypeError) {
      throw new Error(
        "Cannot connect to FastAPI at " +
          API_BASE_URL +
          ". Check the backend URL and CORS settings.",
        { cause: error }
      );
    }

    throw error;
  } finally {
    clearTimeout(timeoutId);

    if (externalSignal) {
      externalSignal.removeEventListener(
        "abort",
        abortFromExternalSignal
      );
    }
  }
}

// =========================================================
// AUTHENTICATION
// =========================================================

// POST /api/auth/register
// Public registration: Attendee, Organizer, Vendor.
export function registerUser(user) {
  return apiRequest("/auth/register", {
    method: "POST",
    body: JSON.stringify(user),
  });
}

// POST /api/auth/login
// Normal user login.
export async function loginUser(credentials) {
  const data = await apiRequest("/auth/login", {
    method: "POST",
    body: JSON.stringify(credentials),
  });

  if (data.token) {
    localStorage.setItem("token", data.token);
    sessionStorage.removeItem("token");
  }

  if (data.user) {
    localStorage.setItem(
      "user",
      JSON.stringify(data.user)
    );
  }

  return data;
}

// POST /api/auth/admin/login
// Separate administrator login portal.
export async function loginAdmin(credentials) {
  const data = await apiRequest("/auth/admin/login", {
    method: "POST",
    body: JSON.stringify(credentials),
    timeoutMs: 30000,
  });

  if (!data?.token || !data?.user) {
    throw new Error(
      "Admin login failed. Please try again."
    );
  }

  const role = String(data.user.role || "")
    .trim()
    .toLowerCase();

  if (
    role !== "admin" &&
    role !== "administrator"
  ) {
    throw new Error(
      "This account does not have administrator access."
    );
  }

  localStorage.setItem("token", data.token);

  localStorage.setItem(
    "user",
    JSON.stringify(data.user)
  );

  sessionStorage.removeItem("token");
  sessionStorage.removeItem("user");

  return data;
}

// GET /api/auth/me
export async function getCurrentUser() {
  const data = await apiRequest("/auth/me");

  if (data.user) {
    localStorage.setItem(
      "user",
      JSON.stringify(data.user)
    );

    return data.user;
  }

  return data;
}

// Clear authentication details.
export function logoutUser() {
  localStorage.removeItem("token");
  localStorage.removeItem("user");

  sessionStorage.removeItem("token");
  sessionStorage.removeItem("user");
}

// =========================================================
// VENDOR ASSIGNED EVENTS
// GET /api/vendors/events/assigned
// =========================================================

export async function getMyAssignedEvents() {
  const response = await apiRequest(
    "/vendors/events/assigned",
    { method: "GET" }
  );

  if (Array.isArray(response)) {
    return response;
  }

  if (Array.isArray(response?.events)) {
    return response.events;
  }

  if (Array.isArray(response?.assigned_events)) {
    return response.assigned_events;
  }

  return [];
}

// =========================================================
// EVENTS
// =========================================================

// GET /api/events/
export function getEvents() {
  return apiRequest("/events/");
}

// POST /api/events/
export function createEvent(event) {
  return apiRequest("/events/", {
    method: "POST",
    body: JSON.stringify(event),
  });
}

// GET /api/events/{id}
export function getEvent(id) {
  return apiRequest(
    `/events/${encodeURIComponent(id)}`
  );
}

// PUT /api/events/{id}
export function updateEvent(id, event) {
  return apiRequest(
    `/events/${encodeURIComponent(id)}`,
    {
      method: "PUT",
      body: JSON.stringify(event),
    }
  );
}

// DELETE /api/events/{id}
export function deleteEvent(id) {
  return apiRequest(
    `/events/${encodeURIComponent(id)}`,
    { method: "DELETE" }
  );
}

// =========================================================
// VENUES
// =========================================================

// GET /api/venues/
export function getVenues() {
  return apiRequest("/venues/");
}

// GET /api/venues/{id}
export function getVenue(id) {
  return apiRequest(
    `/venues/${encodeURIComponent(id)}`
  );
}

// POST /api/venues/
export function createVenue(venue) {
  return apiRequest("/venues/", {
    method: "POST",
    body: JSON.stringify(venue),
  });
}

// PUT /api/venues/{id}
export function updateVenue(id, venue) {
  return apiRequest(
    `/venues/${encodeURIComponent(id)}`,
    {
      method: "PUT",
      body: JSON.stringify(venue),
    }
  );
}

// DELETE /api/venues/{id}
export function deleteVenue(id) {
  return apiRequest(
    `/venues/${encodeURIComponent(id)}`,
    { method: "DELETE" }
  );
}

// =========================================================
// RESOURCES
// =========================================================

// GET /api/resources/
export function getResources() {
  return apiRequest("/resources/");
}

// GET /api/resources/{id}
export function getResource(id) {
  return apiRequest(
    `/resources/${encodeURIComponent(id)}`
  );
}

// POST /api/resources/
export function createResource(resource) {
  return apiRequest("/resources/", {
    method: "POST",
    body: JSON.stringify(resource),
  });
}

// PUT /api/resources/{id}
export function updateResource(id, resource) {
  return apiRequest(
    `/resources/${encodeURIComponent(id)}`,
    {
      method: "PUT",
      body: JSON.stringify(resource),
    }
  );
}

// DELETE /api/resources/{id}
export function deleteResource(id) {
  return apiRequest(
    `/resources/${encodeURIComponent(id)}`,
    { method: "DELETE" }
  );
}

// =========================================================
// BACKEND HEALTH CHECK
// GET /api/health
// =========================================================

export function checkBackendHealth() {
  return apiRequest("/health", {
    method: "GET",
  });
}

// =========================================================
// ATTENDEE REGISTRATION
// POST /api/attendees/register
// =========================================================

export function registerAttendee(attendee) {
  return apiRequest("/attendees/register", {
    method: "POST",
    body: JSON.stringify({
      name: attendee.name?.trim(),
      email: attendee.email?.trim().toLowerCase(),
      phone: attendee.phone?.trim(),
      event_id: attendee.event_id?.trim(),
      category: attendee.category?.trim(),
    }),
  });
}

// =========================================================
// LOGGED-IN ATTENDEE REGISTRATIONS
// GET /api/attendees/my-registrations
// =========================================================

export async function getMyRegistrations() {
  const response = await apiRequest(
    "/attendees/my-registrations",
    { method: "GET" }
  );

  if (Array.isArray(response)) {
    return response;
  }

  if (Array.isArray(response?.registrations)) {
    return response.registrations;
  }

  return [];
}

// =========================================================
// DIGITAL TICKETS
// =========================================================

// GET /api/tickets
export async function getMyTickets() {
  const response = await apiRequest("/tickets", {
    method: "GET",
  });

  return Array.isArray(response?.tickets)
    ? response.tickets
    : [];
}

// GET /api/tickets/{ticket_id}
export async function getTicket(ticketId) {
  return apiRequest(
    `/tickets/${encodeURIComponent(ticketId)}`,
    { method: "GET" }
  );
}

// GET /api/tickets/verify/{ticket_id}
export async function verifyTicket(ticketId) {
  return apiRequest(
    `/tickets/verify/${encodeURIComponent(ticketId)}`,
    { method: "GET" }
  );
}

// POST /api/tickets/{ticket_id}/check-in
export async function checkInTicket(ticketId) {
  return apiRequest(
    `/tickets/${encodeURIComponent(ticketId)}/check-in`,
    { method: "POST" }
  );
}

// PATCH /api/tickets/{ticket_id}/cancel
export async function cancelTicket(ticketId) {
  return apiRequest(
    `/tickets/${encodeURIComponent(ticketId)}/cancel`,
    { method: "PATCH" }
  );
}

// =========================================================
// UNREGISTER FROM AN EVENT
// DELETE /api/attendees/registrations/{registration_id}
// =========================================================

export function unregisterAttendee(registrationId) {
  return apiRequest(
    `/attendees/registrations/${encodeURIComponent(
      registrationId
    )}`,
    { method: "DELETE" }
  );
}

// =========================================================
// VENDOR MANAGEMENT
// =========================================================

// POST /api/vendors/profile
export function createVendorProfile(vendor) {
  return apiRequest("/vendors/profile", {
    method: "POST",
    body: JSON.stringify(vendor),
  });
}

// GET /api/vendors/profile/me
export function getMyVendorProfile() {
  return apiRequest("/vendors/profile/me", {
    method: "GET",
  });
}

// PUT /api/vendors/profile/me
export function updateMyVendorProfile(vendor) {
  return apiRequest("/vendors/profile/me", {
    method: "PUT",
    body: JSON.stringify(vendor),
  });
}

// GET /api/vendors/
export function getApprovedVendors(params = {}) {
  const query = new URLSearchParams();

  if (params.category) {
    query.set("category", params.category);
  }

  if (params.city) {
    query.set("city", params.city);
  }

  if (params.search) {
    query.set("search", params.search);
  }

  if (params.skip !== undefined) {
    query.set("skip", String(params.skip));
  }

  if (params.limit !== undefined) {
    query.set("limit", String(params.limit));
  }

  const queryString = query.toString();

  return apiRequest(
    `/vendors/${queryString ? `?${queryString}` : ""}`,
    { method: "GET" }
  );
}

// GET /api/vendors/{vendor_id}
export function getVendorDetails(vendorId) {
  return apiRequest(
    `/vendors/${encodeURIComponent(vendorId)}`,
    { method: "GET" }
  );
}

// =========================================================
// ADMIN VENDOR MANAGEMENT
// =========================================================

// GET /api/vendors/admin/applications
export function getVendors(params = {}) {
  const query = new URLSearchParams();

  if (params.status) {
    query.set("status", params.status);
  }

  if (params.skip !== undefined) {
    query.set("skip", String(params.skip));
  }

  if (params.limit !== undefined) {
    query.set("limit", String(params.limit));
  }

  const queryString = query.toString();

  return apiRequest(
    `/vendors/admin/applications${
      queryString ? `?${queryString}` : ""
    }`,
    { method: "GET" }
  );
}

// PUT /api/vendors/admin/{vendor_id}/approval
export function approveVendor(vendorId) {
  return apiRequest(
    `/vendors/admin/${encodeURIComponent(vendorId)}/approval`,
    {
      method: "PUT",
      body: JSON.stringify({
        status: "Approved",
      }),
    }
  );
}

// PUT /api/vendors/admin/{vendor_id}/approval
export function rejectVendor(vendorId) {
  return apiRequest(
    `/vendors/admin/${encodeURIComponent(vendorId)}/approval`,
    {
      method: "PUT",
      body: JSON.stringify({
        status: "Rejected",
      }),
    }
  );
}

// =========================================================
// SPONSORSHIPS
// =========================================================

// GET /api/sponsorships/
export function getSponsorships(params = {}) {
  const query = new URLSearchParams();

  if (params.event_id) {
    query.set("event_id", params.event_id);
  }

  if (params.status) {
    query.set("status", params.status);
  }

  if (params.search) {
    query.set("search", params.search);
  }

  const queryString = query.toString();

  return apiRequest(
    `/sponsorships/${queryString ? `?${queryString}` : ""}`
  );
}

// GET /api/sponsorships/event/{event_id}
export function getEventSponsorships(eventId) {
  return apiRequest(
    `/sponsorships/event/${encodeURIComponent(eventId)}`
  );
}

// GET /api/sponsorships/{id}
export function getSponsorship(id) {
  return apiRequest(
    `/sponsorships/${encodeURIComponent(id)}`
  );
}

// POST /api/sponsorships/
export function createSponsorship(data) {
  return apiRequest("/sponsorships/", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

// PUT /api/sponsorships/{id}
export function updateSponsorship(id, data) {
  return apiRequest(
    `/sponsorships/${encodeURIComponent(id)}`,
    {
      method: "PUT",
      body: JSON.stringify(data),
    }
  );
}

// DELETE /api/sponsorships/{id}
export function deleteSponsorship(id) {
  return apiRequest(
    `/sponsorships/${encodeURIComponent(id)}`,
    { method: "DELETE" }
  );
}

// =========================================================
// NOTIFICATIONS
// =========================================================

export function getNotifications(params = {}) {
  const query = new URLSearchParams();

  if (params.unread_only !== undefined) {
    query.set(
      "unread_only",
      String(params.unread_only)
    );
  }

  if (params.limit !== undefined) {
    query.set("limit", String(params.limit));
  }

  if (params.skip !== undefined) {
    query.set("skip", String(params.skip));
  }

  const suffix = query.toString()
    ? `?${query.toString()}`
    : "";

  return apiRequest(`/notifications/${suffix}`);
}

export function getUnreadNotificationCount() {
  return apiRequest("/notifications/unread-count");
}

export function markNotificationRead(notificationId) {
  return apiRequest(
    `/notifications/${encodeURIComponent(notificationId)}/read`,
    { method: "PATCH" }
  );
}

export function markAllNotificationsRead() {
  return apiRequest("/notifications/read-all", {
    method: "PATCH",
  });
}

export function deleteNotification(notificationId) {
  return apiRequest(
    `/notifications/${encodeURIComponent(notificationId)}`,
    { method: "DELETE" }
  );
}

// =========================================================
// RESOURCE OPTIMIZATION
// =========================================================

export function getResourceOptimizationOverview() {
  return apiRequest("/resource-optimization/overview");
}

export function getResourceAvailability(params = {}) {
  const query = new URLSearchParams();

  if (params.start_datetime) {
    query.set("start_datetime", params.start_datetime);
  }

  if (params.end_datetime) {
    query.set("end_datetime", params.end_datetime);
  }

  if (params.exclude_event_id) {
    query.set("exclude_event_id", params.exclude_event_id);
  }

  const suffix = query.toString()
    ? `?${query.toString()}`
    : "";

  return apiRequest(
    `/resource-optimization/availability${suffix}`
  );
}

export function getResourceOptimizationConflicts(params = {}) {
  const query = new URLSearchParams();

  if (params.start_datetime) {
    query.set("start_datetime", params.start_datetime);
  }

  if (params.end_datetime) {
    query.set("end_datetime", params.end_datetime);
  }

  const suffix = query.toString()
    ? `?${query.toString()}`
    : "";

  return apiRequest(
    `/resource-optimization/conflicts${suffix}`
  );
}

export function getResourceRecommendations(payload) {
  return apiRequest("/resource-optimization/recommendations", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// =========================================================
// FORECASTING
// =========================================================

export function getAttendanceForecast(months = 6) {
  const safeMonths = Math.min(
    24,
    Math.max(1, Number(months) || 6)
  );

  return apiRequest(
    `/forecasting/attendance?months=${safeMonths}`
  );
}

export function getAttendanceForecastV2(months = 6, buffer = 0.15) {
  const safeMonths = Math.min(
    12,
    Math.max(1, Math.round(Number(months) || 6))
  );
  const parsedBuffer = Number(buffer);
  const safeBuffer = Number.isFinite(parsedBuffer)
    ? Math.min(0.5, Math.max(0, parsedBuffer))
    : 0.15;

  return apiRequest(
    `/forecasting/v2/attendance?months=${safeMonths}&buffer=${safeBuffer}`
  );
}

// =========================================================
// TESTING & PERFORMANCE
// =========================================================

// GET /api/testing/health
export function getTestingHealth() {
  return apiRequest("/testing/health", {
    method: "GET",
  });
}

// GET /api/testing/database
export function runDatabaseTest() {
  return apiRequest("/testing/database", {
    method: "GET",
  });
}

// GET /api/testing/performance
export function runPerformanceTest() {
  return apiRequest("/testing/performance", {
    method: "GET",
  });
}

// GET /api/testing/performance/batch?iterations=5
export function runBatchPerformanceTest(iterations = 5) {
  const safeIterations = Math.min(
    20,
    Math.max(1, Number(iterations) || 5)
  );

  return apiRequest(
    `/testing/performance/batch?iterations=${safeIterations}`,
    { method: "GET" }
  );
}

// GET /api/testing/history?limit=20
export function getTestingHistory(limit = 20) {
  const safeLimit = Math.min(
    100,
    Math.max(1, Number(limit) || 20)
  );

  return apiRequest(
    `/testing/history?limit=${safeLimit}`,
    { method: "GET" }
  );
}

// GET /api/testing/summary
export function getTestingSummary() {
  return apiRequest("/testing/summary", {
    method: "GET",
  });
}

// GET /api/testing/load-readiness
export function getLoadReadiness() {
  return apiRequest("/testing/load-readiness", {
    method: "GET",
  });
}

// POST /api/testing/run-suite
export function runTestingSuite() {
  return apiRequest("/testing/run-suite", {
    method: "POST",
    timeoutMs: 30000,
  });
}

// =========================================================
// STAGE 2: CATEGORIES
// =========================================================

export function getCategories(includeInactive = false) {
  const qs = includeInactive ? "?include_inactive=true" : "";
  return apiRequest(`/categories/${qs}`);
}

export function createCategory(payload) {
  return apiRequest("/categories/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateCategory(categoryId, payload) {
  return apiRequest(`/categories/${encodeURIComponent(categoryId)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function toggleCategoryStatus(categoryId, isActive) {
  return apiRequest(`/categories/${encodeURIComponent(categoryId)}/status`, {
    method: "PATCH",
    body: JSON.stringify({ is_active: isActive }),
  });
}

export function deleteCategory(categoryId) {
  return apiRequest(`/categories/${encodeURIComponent(categoryId)}`, {
    method: "DELETE",
  });
}

// =========================================================
// STAGE 2: VENUE AVAILABILITY CHECK
// =========================================================

export function checkVenueAvailability(params = {}) {
  const qs = new URLSearchParams();
  if (params.venue_id) qs.set("venue_id", params.venue_id);
  if (params.event_date) qs.set("event_date", params.event_date);
  if (params.end_date) qs.set("end_date", params.end_date);
  if (params.start_time) qs.set("start_time", params.start_time);
  if (params.end_time) qs.set("end_time", params.end_time);
  if (params.exclude_event_id) qs.set("exclude_event_id", params.exclude_event_id);
  return apiRequest(`/venues/availability?${qs.toString()}`);
}

// =========================================================
// STAGE 2: EVENT LIFECYCLE & ADMIN APPROVALS
// =========================================================

export function getOrganizerLifecycleStats() {
  return apiRequest("/event-lifecycle/organizer/stats");
}

export function getAdminApprovalQueue(status = "SUBMITTED") {
  return apiRequest(
    `/event-lifecycle/admin/queue?status=${encodeURIComponent(status)}`
  );
}

export function getEventLifecycleHistory(eventId) {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/history`
  );
}

export function submitEventForApproval(eventId, note = "") {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/submit`,
    { method: "POST", body: JSON.stringify({ note }) }
  );
}

export function approveLifecycleEvent(eventId, note = "") {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/approve`,
    { method: "POST", body: JSON.stringify({ note }) }
  );
}

export function rejectLifecycleEvent(eventId, reason) {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/reject`,
    { method: "POST", body: JSON.stringify({ reason }) }
  );
}

export function requestEventChanges(eventId, reason) {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/request-changes`,
    { method: "POST", body: JSON.stringify({ reason }) }
  );
}

export function publishLifecycleEvent(eventId, note = "") {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/publish`,
    { method: "POST", body: JSON.stringify({ note }) }
  );
}

export function transitionLifecycleEvent(eventId, targetStatus, note = "") {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/transition`,
    { method: "POST", body: JSON.stringify({ target_status: targetStatus, note }) }
  );
}

export function cancelLifecycleEvent(eventId, note = "") {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/cancel`,
    { method: "POST", body: JSON.stringify({ note }) }
  );
}

export function archiveLifecycleEvent(eventId) {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/archive`,
    { method: "POST" }
  );
}

export function duplicateLifecycleEvent(eventId) {
  return apiRequest(
    `/event-lifecycle/${encodeURIComponent(eventId)}/duplicate`,
    { method: "POST" }
  );
}

// =========================================================
// STAGE 2: PUBLIC EVENT MARKETPLACE
// =========================================================

export function getMarketplaceHighlights() {
  return apiRequest("/marketplace/highlights");
}

export function searchMarketplaceEvents(params = {}) {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([key, val]) => {
    if (val !== undefined && val !== null && String(val).trim() !== "") {
      qs.set(key, String(val));
    }
  });
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(`/marketplace/events${suffix}`);
}

export function getMarketplaceEventDetail(eventId) {
  return apiRequest(`/marketplace/events/${encodeURIComponent(eventId)}`);
}

export function toggleEventBookmark(eventId) {
  return apiRequest(
    `/marketplace/events/${encodeURIComponent(eventId)}/bookmark`,
    { method: "POST" }
  );
}

export function getUserBookmarks() {
  return apiRequest("/marketplace/bookmarks");
}

// =========================================================
// STAGE 3: TICKET TYPES, WAITLIST, PAYMENTS & REFUNDS
// =========================================================

export function getTicketTypesForEvent(eventId, includeInactive = false) {
  const qs = includeInactive ? "?include_inactive=true" : "";
  return apiRequest(`/ticket-types/event/${encodeURIComponent(eventId)}${qs}`);
}

export function createTicketType(payload) {
  return apiRequest("/ticket-types/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function toggleTicketTypeStatus(ticketTypeId, isActive) {
  return apiRequest(`/ticket-types/${encodeURIComponent(ticketTypeId)}/status`, {
    method: "PATCH",
    body: JSON.stringify({ is_active: isActive }),
  });
}

export function deleteTicketType(ticketTypeId) {
  return apiRequest(`/ticket-types/${encodeURIComponent(ticketTypeId)}`, {
    method: "DELETE",
  });
}

export function revokeTicket(ticketId) {
  return apiRequest(`/tickets/${encodeURIComponent(ticketId)}/revoke`, {
    method: "POST",
  });
}

export function checkOutTicket(ticketId) {
  return apiRequest(`/tickets/${encodeURIComponent(ticketId)}/check-out`, {
    method: "POST",
  });
}

export function joinWaitlist(payload) {
  return apiRequest("/waitlist/join", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getMyWaitlist() {
  return apiRequest("/waitlist/my");
}

export function getEventWaitlist(eventId) {
  return apiRequest(`/waitlist/event/${encodeURIComponent(eventId)}`);
}

export function leaveWaitlist(entryId) {
  return apiRequest(`/waitlist/${encodeURIComponent(entryId)}`, {
    method: "DELETE",
  });
}

export function promoteNextWaitlisted(eventId, offerHours = 24) {
  return apiRequest(`/waitlist/event/${encodeURIComponent(eventId)}/promote`, {
    method: "POST",
    body: JSON.stringify({ offer_hours: offerHours }),
  });
}

export function acceptWaitlistOffer(entryId) {
  return apiRequest(`/waitlist/${encodeURIComponent(entryId)}/accept`, {
    method: "POST",
  });
}

export function expireWaitlistOffers(eventId, autoPromote = true) {
  return apiRequest(
    `/waitlist/event/${encodeURIComponent(eventId)}/expire-offers?auto_promote=${autoPromote}`,
    { method: "POST" }
  );
}

export function getPaymentConfig() {
  return apiRequest("/payments/config");
}

export function createPaymentOrder(payload) {
  return apiRequest("/payments/orders", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getMyPayments() {
  return apiRequest("/payments/my");
}

export function requestPaymentRefund(paymentId, reason) {
  return apiRequest("/payments/refunds", {
    method: "POST",
    body: JSON.stringify({ payment_id: paymentId, reason }),
  });
}

export function getMyRefunds() {
  return apiRequest("/payments/refunds/my");
}

// =========================================================
// STAGE 4: VENDOR BOOKINGS, FINANCE & SPONSORSHIP PACKAGES
// =========================================================

export function getMyVendorBookings() {
  return apiRequest("/vendor-bookings/my");
}

export function createVendorBooking(payload) {
  return apiRequest("/vendor-bookings/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function submitVendorQuotation(bookingId, payload) {
  return apiRequest(`/vendor-bookings/${encodeURIComponent(bookingId)}/quote`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function respondVendorQuotation(bookingId, decision, note = "") {
  return apiRequest(`/vendor-bookings/${encodeURIComponent(bookingId)}/respond`, {
    method: "POST",
    body: JSON.stringify({ decision, note }),
  });
}

export function transitionVendorBooking(bookingId, targetStatus, note = "") {
  return apiRequest(`/vendor-bookings/${encodeURIComponent(bookingId)}/transition`, {
    method: "POST",
    body: JSON.stringify({ target_status: targetStatus, note }),
  });
}

export function getFinanceOverview(eventId = "") {
  const qs = eventId ? `?event_id=${encodeURIComponent(eventId)}` : "";
  return apiRequest(`/finance/overview${qs}`);
}

export function getFinancialAuditLogs(limit = 50) {
  return apiRequest(`/finance/audit-logs?limit=${limit}`);
}

export function getSponsorshipPackages(eventId, includeDrafts = false) {
  const qs = includeDrafts ? "?include_drafts=true" : "";
  return apiRequest(`/sponsorship-packages/event/${encodeURIComponent(eventId)}${qs}`);
}

export function createSponsorshipPackage(payload) {
  return apiRequest("/sponsorship-packages/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getSponsorshipApplications(eventId) {
  return apiRequest(`/sponsorship-packages/event/${encodeURIComponent(eventId)}/applications`);
}

export function reviewSponsorshipApplication(applicationId, decision, note = "") {
  return apiRequest(`/sponsorship-packages/applications/${encodeURIComponent(applicationId)}/review`, {
    method: "PATCH",
    body: JSON.stringify({ decision, note }),
  });
}

// =========================================================
// STAGE 5: OPERATIONS, SESSIONS, ANNOUNCEMENTS & FEEDBACK
// =========================================================

export function getOperationalTasks(eventId = "") {
  const qs = eventId ? `?event_id=${encodeURIComponent(eventId)}` : "";
  return apiRequest(`/operations/tasks${qs}`);
}

export function createOperationalTask(payload) {
  return apiRequest("/operations/tasks", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateOperationalTask(taskId, payload) {
  return apiRequest(`/operations/tasks/${encodeURIComponent(taskId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function getEventReadiness(eventId) {
  return apiRequest(`/operations/readiness/${encodeURIComponent(eventId)}`);
}

export function getIncidents(eventId = "") {
  const qs = eventId ? `?event_id=${encodeURIComponent(eventId)}` : "";
  return apiRequest(`/operations/incidents${qs}`);
}

export function createIncident(payload) {
  return apiRequest("/operations/incidents", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getEventSessions(eventId) {
  return apiRequest(`/communication/sessions/event/${encodeURIComponent(eventId)}`);
}

export function createEventSession(payload) {
  return apiRequest("/communication/sessions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getAnnouncements(eventId = "", status = "PUBLISHED") {
  const qs = new URLSearchParams();
  if (eventId) qs.set("event_id", eventId);
  if (status) qs.set("status", status);
  return apiRequest(`/communication/announcements?${qs.toString()}`);
}

export function createAnnouncement(payload) {
  return apiRequest("/communication/announcements", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getNotificationPreferences() {
  return apiRequest("/communication/preferences");
}

export function updateNotificationPreferences(payload) {
  return apiRequest("/communication/preferences", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function submitEventFeedback(payload) {
  return apiRequest("/feedback/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getEventFeedbackAnalytics(eventId) {
  return apiRequest(`/feedback/event/${encodeURIComponent(eventId)}/analytics`);
}

// =========================================================
// FINAL RELEASE: ACCOUNT, ANALYTICS, ASSISTANT & ADMIN
// =========================================================

export function getAccountProfile() {
  return apiRequest("/account/profile");
}

export function updateAccountProfile(payload) {
  return apiRequest("/account/profile", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function changeAccountPassword(currentPassword, newPassword) {
  return apiRequest("/account/change-password", {
    method: "POST",
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
}

export function getAnalyticsOverview() {
  return apiRequest("/analytics/overview");
}

export function askEventoraAssistant(prompt) {
  return apiRequest("/assistant/ask", {
    method: "POST",
    body: JSON.stringify({ prompt }),
  });
}

export function getAdminUsers() {
  return apiRequest("/admin/users");
}

export function updateAdminUserRole(userId, role) {
  return apiRequest(`/admin/users/${encodeURIComponent(userId)}/role`, {
    method: "PATCH",
    body: JSON.stringify({ role }),
  });
}

export function getAdminIntegrationsHealth() {
  return apiRequest("/admin/integrations/health");
}
