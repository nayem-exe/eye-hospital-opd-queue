import React, { useState } from "react";
import { Calendar, Clock, Search, CheckCircle2, AlertCircle } from "lucide-react";
import { api } from "../api";
import { PriorityBadges, StageBadge, StatusBadge } from "./PriorityBadge";

const TIME_SLOTS = [
  "09:00:00",
  "09:30:00",
  "10:00:00",
  "10:30:00",
  "11:00:00",
  "11:30:00",
  "12:00:00",
  "14:00:00",
  "14:30:00",
  "15:00:00",
  "15:30:00",
  "16:00:00",
];

const EYE_SIDES = [
  { code: "OU", label: "OU · Both Eyes" },
  { code: "OD", label: "OD · Right Eye" },
  { code: "OS", label: "OS · Left Eye" },
  { code: "NONE", label: "General" },
];

const EYE_COMPLAINT_PRESETS = [
  "Blurry vision / glasses check",
  "Cataract evaluation",
  "Diabetic retinopathy screening",
  "Eye pressure (IOP) check",
  "Red / painful eye",
];

function todayISO() {
  const now = new Date();
  const offset = now.getTimezoneOffset();
  const local = new Date(now.getTime() - offset * 60000);
  return local.toISOString().split("T")[0];
}

export default function PatientBookingTab({ doctors, onDataChanged }) {
  const [form, setForm] = useState({
    doctor_id: doctors[0]?.id ? String(doctors[0].id) : "",
    appointment_date: todayISO(),
    slot_time: "10:00:00",
    full_name: "",
    phone: "",
    age: "",
    gender: "MALE",
    eye_side: "OU",
    reason: "",
  });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [bookedAppt, setBookedAppt] = useState(null);

  // Live queue status lookup
  const [lookupQuery, setLookupQuery] = useState("");
  const [lookupResults, setLookupResults] = useState(null);
  const [lookupError, setLookupError] = useState("");
  const [lookingUp, setLookingUp] = useState(false);

  const selectedDoctorId = form.doctor_id || (doctors[0]?.id ? String(doctors[0].id) : "");

  async function handleBook(e) {
    e.preventDefault();
    setError("");
    setBookedAppt(null);
    setSubmitting(true);
    try {
      const formattedReason = form.reason.trim()
        ? form.eye_side !== "NONE"
          ? `[${form.eye_side}] ${form.reason.trim()}`
          : form.reason.trim()
        : form.eye_side !== "NONE"
          ? `[${form.eye_side}] General eye consultation`
          : null;
      const result = await api.createAppointment({
        doctor_id: Number(selectedDoctorId),
        appointment_date: form.appointment_date,
        slot_time: form.slot_time,
        full_name: form.full_name,
        phone: form.phone,
        age: Number(form.age),
        gender: form.gender,
        reason: formattedReason,
      });
      setBookedAppt(result);
      setForm((prev) => ({ ...prev, full_name: "", phone: "", age: "", reason: "" }));
      onDataChanged?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleLookup(e) {
    e.preventDefault();
    setLookupError("");
    setLookupResults(null);
    const trimmed = lookupQuery.trim();
    if (!trimmed) return;
    setLookingUp(true);
    try {
      const isCode = trimmed.includes("-") || /^[a-zA-Z]/.test(trimmed);
      const data = await api.lookupQueueStatus(
        isCode ? { tokenCode: trimmed } : { phone: trimmed }
      );
      setLookupResults(data);
    } catch (err) {
      setLookupError(err.message);
    } finally {
      setLookingUp(false);
    }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      {/* Left: Appointment Booking Form */}
      <div className="lg:col-span-7 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-5 flex items-center justify-between">
          <div>
            <h2 className="text-lg font-bold text-slate-900">Book Eye OPD Appointment</h2>
            <p className="text-sm text-slate-500">
              Select an ophthalmology clinic or optometry slot. Checked-in bookings receive Priority P2.
            </p>
          </div>
          <Calendar className="h-5 w-5 text-sky-600" />
        </div>

        <div className="mb-5 rounded-xl border border-sky-100 bg-sky-50/70 px-4 py-3 text-xs text-sky-900">
          <span className="font-bold">Two-Stage Eye OPD Flow:</span> Specialist visits begin at{" "}
          <strong>Stage 1 (Optometry &amp; Vision/IOP Workup)</strong> and automatically move into{" "}
          <strong>Stage 2 (Specialist Doctor Queue)</strong> once pre-screening finishes.
        </div>

        {error && (
          <div className="mb-4 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {bookedAppt && (
          <div className="mb-5 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
            <div className="flex items-center gap-2 font-semibold">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              Appointment Confirmed — {bookedAppt.booking_code}
            </div>
            <p className="mt-1 text-emerald-800">
              {bookedAppt.patient_name} with <strong>{bookedAppt.doctor_name}</strong> ({bookedAppt.department}, Room{" "}
              {bookedAppt.room_number}) on {bookedAppt.appointment_date} at {bookedAppt.slot_time.slice(0, 5)}.
            </p>
          </div>
        )}

        <form onSubmit={handleBook} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Doctor &amp; Department
              </label>
              <select
                required
                value={selectedDoctorId}
                onChange={(e) => setForm({ ...form, doctor_id: e.target.value })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm focus:border-sky-500 focus:outline-none"
              >
                {doctors.map((doc) => (
                  <option key={doc.id} value={doc.id} disabled={!doc.is_available}>
                    {doc.name} — {doc.department} ({doc.room_number})
                    {!doc.is_available ? " [Unavailable]" : ""}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Appointment Date
              </label>
              <input
                type="date"
                required
                min={todayISO()}
                value={form.appointment_date}
                onChange={(e) => setForm({ ...form, appointment_date: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm focus:border-sky-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Select Time Slot
            </label>
            <div className="grid grid-cols-4 gap-2 sm:grid-cols-6">
              {TIME_SLOTS.map((slot) => {
                const active = form.slot_time === slot;
                return (
                  <button
                    key={slot}
                    type="button"
                    onClick={() => setForm({ ...form, slot_time: slot })}
                    className={`rounded-lg border px-2 py-2 text-xs font-semibold transition ${
                      active
                        ? "border-sky-600 bg-sky-600 text-white shadow-sm"
                        : "border-slate-200 bg-slate-50 text-slate-700 hover:border-sky-300 hover:bg-sky-50"
                    }`}
                  >
                    {slot.slice(0, 5)}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Patient Full Name
              </label>
              <input
                type="text"
                required
                minLength={2}
                placeholder="e.g., Nadia Sultana"
                value={form.full_name}
                onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm focus:border-sky-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Phone Number
              </label>
              <input
                type="tel"
                required
                placeholder="e.g., 01711000222"
                value={form.phone}
                onChange={(e) => setForm({ ...form, phone: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm focus:border-sky-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Affected Eye &amp; Common Eye Complaints
            </label>
            <div className="mb-2 grid grid-cols-4 gap-2">
              {EYE_SIDES.map((side) => (
                <button
                  key={side.code}
                  type="button"
                  onClick={() => setForm({ ...form, eye_side: side.code })}
                  className={`rounded-lg border px-2 py-1.5 text-xs font-semibold transition ${
                    form.eye_side === side.code
                      ? "border-indigo-600 bg-indigo-50 text-indigo-800"
                      : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  {side.label}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap gap-1.5">
              {EYE_COMPLAINT_PRESETS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => setForm({ ...form, reason: preset })}
                  className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:border-sky-300 hover:bg-sky-50 hover:text-sky-800"
                >
                  + {preset}
                </button>
              ))}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Age
              </label>
              <input
                type="number"
                required
                min={0}
                max={120}
                placeholder="Age"
                value={form.age}
                onChange={(e) => setForm({ ...form, age: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm focus:border-sky-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Gender
              </label>
              <select
                value={form.gender}
                onChange={(e) => setForm({ ...form, gender: e.target.value })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm focus:border-sky-500 focus:outline-none"
              >
                <option value="MALE">Male</option>
                <option value="FEMALE">Female</option>
                <option value="OTHER">Other</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Eye Symptom / Reason
              </label>
              <input
                type="text"
                placeholder="e.g., Blurry vision"
                value={form.reason}
                onChange={(e) => setForm({ ...form, reason: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm focus:border-sky-500 focus:outline-none"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={submitting || !selectedDoctorId}
            className="w-full rounded-xl bg-sky-600 px-4 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-sky-700 disabled:opacity-50"
          >
            {submitting ? "Booking Appointment..." : "Confirm Appointment Slot"}
          </button>
        </form>
      </div>

      {/* Right: Live Patient Queue Tracker & Doctor Availability */}
      <div className="space-y-6 lg:col-span-5">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h3 className="text-base font-bold text-slate-900">Track My Queue Position</h3>
              <p className="text-xs text-slate-500">
                Enter your token code (e.g., CAT-002) or phone number.
              </p>
            </div>
            <Clock className="h-5 w-5 text-indigo-600" />
          </div>

          <form onSubmit={handleLookup} className="flex gap-2">
            <input
              type="text"
              placeholder="CAT-002 or 01711000101"
              value={lookupQuery}
              onChange={(e) => setLookupQuery(e.target.value)}
              className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={lookingUp}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Search className="h-4 w-4" />
              Check
            </button>
          </form>

          {lookupError && <p className="mt-3 text-xs text-rose-600">{lookupError}</p>}

          {lookupResults !== null && (
            <div className="mt-4 space-y-3">
              {lookupResults.length === 0 ? (
                <p className="rounded-xl bg-slate-50 p-3 text-xs text-slate-500">
                  No active queue token found today for "{lookupQuery}".
                </p>
              ) : (
                lookupResults.map((tok) => (
                  <div key={tok.id} className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-lg font-extrabold text-slate-900">{tok.token_code}</span>
                      <div className="flex items-center gap-1.5">
                        <StageBadge stage={tok.queue_stage} />
                        <StatusBadge status={tok.status} />
                      </div>
                    </div>
                    <p className="mt-1 text-sm font-medium text-slate-700">
                      {tok.doctor_name} · {tok.room_number}
                    </p>
                    {tok.queue_stage === "OPTOMETRY" && tok.target_doctor_name && (
                      <p className="mt-0.5 text-xs text-violet-700 font-medium">
                        Next after Optometry → {tok.target_doctor_name} ({tok.target_room_number})
                      </p>
                    )}
                    <div className="mt-2">
                      <PriorityBadges
                        visitType={tok.visit_type}
                        isSenior={tok.is_senior}
                        priority={tok.priority}
                      />
                    </div>
                    {tok.status === "WAITING" && (
                      <p className="mt-2 text-xs font-semibold text-indigo-700">
                        Patients ahead: {tok.patients_ahead} · Est. wait: ~{tok.estimated_wait_mins} mins
                      </p>
                    )}
                    {tok.status === "CALLING" && (
                      <p className="mt-2 text-xs font-bold text-emerald-700">
                        Please proceed immediately to {tok.room_number}!
                      </p>
                    )}
                  </div>
                ))
              )}
            </div>
          )}
        </div>

        {/* Live Doctor Load Overview */}
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-3 text-base font-bold text-slate-900">
            Today&apos;s Eye Specialists &amp; Optometrists
          </h3>
          <div className="space-y-2.5">
            {doctors.map((doc) => (
              <div
                key={doc.id}
                className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50 px-3.5 py-2.5"
              >
                <div>
                  <p className="text-sm font-semibold text-slate-900">{doc.name}</p>
                  <p className="text-xs text-slate-500">
                    {doc.department} · {doc.room_number} · ~{doc.avg_consult_mins}m/patient
                  </p>
                </div>
                <div className="text-right">
                  {doc.is_available ? (
                    <span className="inline-block rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-semibold text-emerald-700">
                      {doc.waiting_count} waiting
                    </span>
                  ) : (
                    <span className="inline-block rounded-full bg-rose-100 px-2 py-0.5 text-xs font-semibold text-rose-700">
                      Unavailable
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
