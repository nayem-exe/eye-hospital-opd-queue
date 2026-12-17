const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const detail =
      typeof data?.detail === "string"
        ? data.detail
        : Array.isArray(data?.detail)
          ? data.detail.map((err) => `${err.loc?.slice(-1)[0] || "field"}: ${err.msg}`).join("; ")
          : `Request failed with status ${res.status}`;
    throw new Error(detail);
  }
  return data;
}

export const api = {
  getHealth: () => request("/api/health"),

  getDoctors: (department) => {
    const query = department ? `?department=${encodeURIComponent(department)}` : "";
    return request(`/api/doctors${query}`);
  },

  toggleDoctorAvailability: (doctorId, isAvailable) =>
    request(`/api/doctors/${doctorId}/availability`, {
      method: "PATCH",
      body: JSON.stringify({ is_available: isAvailable }),
    }),

  createAppointment: (payload) =>
    request("/api/appointments", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getAppointments: (params = {}) => {
    const search = new URLSearchParams();
    if (params.appointment_date) search.set("appointment_date", params.appointment_date);
    if (params.doctor_id) search.set("doctor_id", String(params.doctor_id));
    if (params.phone) search.set("phone", params.phone);
    if (params.status) search.set("status", params.status);
    const qs = search.toString();
    return request(`/api/appointments${qs ? `?${qs}` : ""}`);
  },

  cancelAppointment: (appointmentId) =>
    request(`/api/appointments/${appointmentId}/cancel`, {
      method: "PATCH",
    }),

  checkinAppointment: (appointmentId) =>
    request(`/api/appointments/${appointmentId}/checkin`, {
      method: "POST",
    }),

  createQueueToken: (payload) =>
    request("/api/queue/tokens", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  callNextPatient: (doctorId) =>
    request(`/api/queue/doctors/${doctorId}/call-next`, {
      method: "POST",
    }),

  updateTokenStatus: (tokenId, status, notes = null) =>
    request(`/api/queue/tokens/${tokenId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, notes }),
    }),

  getQueueBoard: ({ doctorId, department } = {}) => {
    const search = new URLSearchParams();
    if (doctorId) search.set("doctor_id", String(doctorId));
    if (department) search.set("department", department);
    const qs = search.toString();
    return request(`/api/queue/board${qs ? `?${qs}` : ""}`);
  },

  lookupQueueStatus: ({ tokenCode, phone } = {}) => {
    const search = new URLSearchParams();
    if (tokenCode) search.set("token_code", tokenCode);
    if (phone) search.set("phone", phone);
    return request(`/api/queue/lookup?${search.toString()}`);
  },
};
