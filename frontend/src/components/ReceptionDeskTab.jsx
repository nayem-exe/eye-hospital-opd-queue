import React, { useState } from "react";
import { UserPlus, CheckCircle2, AlertCircle, RotateCcw, XCircle } from "lucide-react";
import { api } from "../api";
import { PriorityBadges, StageBadge, StatusBadge } from "./PriorityBadge";

const TRIAGE_PRESETS = [
  "Sudden vision loss / retinal flashes",
  "Chemical splash / ocular trauma",
  "Severe red painful eye",
  "Refraction / glasses check",
];

export default function ReceptionDeskTab({ doctors, appointments, board, onDataChanged }) {
  const [walkIn, setWalkIn] = useState({
    doctor_id: doctors[0]?.id ? String(doctors[0].id) : "",
    full_name: "",
    phone: "",
    age: "",
    gender: "MALE",
    visit_type: "WALK_IN",
    eye_side: "OU",
    notes: "",
  });
  const [phoneFilter, setPhoneFilter] = useState("");
  const [feedback, setFeedback] = useState({ type: "", message: "" });
  const [submitting, setSubmitting] = useState(false);

  const selectedDoctorId = walkIn.doctor_id || (doctors[0]?.id ? String(doctors[0].id) : "");

  const computedPreviewPriority =
    walkIn.visit_type === "EMERGENCY"
      ? "P1 (Emergency)"
      : Number(walkIn.age || 0) >= 60
        ? "P2 (Senior 60+)"
        : "P3 (Walk-In)";

  async function handleRegisterWalkIn(e) {
    e.preventDefault();
    setFeedback({ type: "", message: "" });
    setSubmitting(true);
    try {
      const formattedNotes = walkIn.notes.trim()
        ? walkIn.eye_side !== "NONE"
          ? `[${walkIn.eye_side}] ${walkIn.notes.trim()}`
          : walkIn.notes.trim()
        : walkIn.eye_side !== "NONE"
          ? `[${walkIn.eye_side}] Eye OPD triage`
          : null;
      const token = await api.createQueueToken({
        doctor_id: Number(selectedDoctorId),
        full_name: walkIn.full_name,
        phone: walkIn.phone,
        age: Number(walkIn.age),
        gender: walkIn.gender,
        visit_type: walkIn.visit_type,
        notes: formattedNotes,
      });
      const nextMsg =
        token.queue_stage === "OPTOMETRY" && token.target_doctor_name
          ? ` (Stage 1 Optometry: ${token.doctor_name} → Next: ${token.target_doctor_name})`
          : ` (${token.doctor_name} · ${token.room_number})`;
      setFeedback({
        type: "success",
        message: `Issued Token ${token.token_code} (${token.visit_type}, P${token.priority}) for ${token.patient_name}${nextMsg}.`,
      });
      setWalkIn((prev) => ({ ...prev, full_name: "", phone: "", age: "", notes: "" }));
      onDataChanged?.();
    } catch (err) {
      setFeedback({ type: "error", message: err.message });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCheckIn(apptId) {
    setFeedback({ type: "", message: "" });
    try {
      const token = await api.checkinAppointment(apptId);
      const nextMsg =
        token.queue_stage === "OPTOMETRY" && token.target_doctor_name
          ? ` → Stage 1 Optometry (${token.room_number}), then ${token.target_doctor_name}`
          : "";
      setFeedback({
        type: "success",
        message: `Checked in! Issued token ${token.token_code} for ${token.patient_name}${nextMsg}.`,
      });
      onDataChanged?.();
    } catch (err) {
      setFeedback({ type: "error", message: err.message });
    }
  }

  async function handleCancelAppt(apptId) {
    setFeedback({ type: "", message: "" });
    try {
      const appt = await api.cancelAppointment(apptId);
      setFeedback({
        type: "success",
        message: `Cancelled appointment ${appt.booking_code}.`,
      });
      onDataChanged?.();
    } catch (err) {
      setFeedback({ type: "error", message: err.message });
    }
  }

  async function handleRequeue(tokenId) {
    setFeedback({ type: "", message: "" });
    try {
      const tok = await api.updateTokenStatus(tokenId, "WAITING", "Re-queued by Reception");
      setFeedback({
        type: "success",
        message: `Re-queued ${tok.token_code} back to WAITING.`,
      });
      onDataChanged?.();
    } catch (err) {
      setFeedback({ type: "error", message: err.message });
    }
  }

  const filteredAppointments = appointments.filter((a) => {
    if (!phoneFilter.trim()) return true;
    const q = phoneFilter.trim().toLowerCase();
    return (
      a.patient_phone.toLowerCase().includes(q) ||
      a.patient_name.toLowerCase().includes(q) ||
      a.booking_code.toLowerCase().includes(q)
    );
  });

  const skippedTokens = board?.skipped || [];

  return (
    <div className="space-y-6">
      {feedback.message && (
        <div
          className={`flex items-center gap-2 rounded-xl border p-3.5 text-sm ${
            feedback.type === "error"
              ? "border-rose-200 bg-rose-50 text-rose-800"
              : "border-emerald-200 bg-emerald-50 text-emerald-900"
          }`}
        >
          {feedback.type === "error" ? (
            <AlertCircle className="h-4 w-4 shrink-0" />
          ) : (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          )}
          <span>{feedback.message}</span>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Walk-in / Emergency Registration */}
        <div className="lg:col-span-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-lg font-bold text-slate-900">Eye Triage &amp; Walk-In Intake</h2>
              <p className="text-xs text-slate-500">
                Auto-computes priority: <span className="font-semibold text-slate-700">{computedPreviewPriority}</span>
              </p>
            </div>
            <UserPlus className="h-5 w-5 text-rose-600" />
          </div>

          <form onSubmit={handleRegisterWalkIn} className="space-y-3.5">
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase text-slate-600">
                Visit Priority Type
              </label>
              <div className="grid grid-cols-2 gap-2">
                {["WALK_IN", "EMERGENCY"].map((type) => (
                  <button
                    key={type}
                    type="button"
                    onClick={() => setWalkIn({ ...walkIn, visit_type: type })}
                    className={`rounded-xl border px-3 py-2 text-xs font-bold transition ${
                      walkIn.visit_type === type
                        ? type === "EMERGENCY"
                          ? "border-rose-600 bg-rose-600 text-white"
                          : "border-slate-900 bg-slate-900 text-white"
                        : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                    }`}
                  >
                    {type === "EMERGENCY" ? "OCULAR EMERGENCY (P1)" : "WALK-IN (P3 / Senior P2)"}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold uppercase text-slate-600">Doctor</label>
              <select
                required
                value={selectedDoctorId}
                onChange={(e) => setWalkIn({ ...walkIn, doctor_id: e.target.value })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
              >
                {doctors.map((doc) => (
                  <option key={doc.id} value={doc.id} disabled={!doc.is_available}>
                    {doc.name} ({doc.dept_code} · {doc.room_number})
                    {!doc.is_available ? " [Unavailable]" : ""}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs font-semibold uppercase text-slate-600">
                  Full Name
                </label>
                <input
                  type="text"
                  required
                  minLength={2}
                  placeholder="Patient name"
                  value={walkIn.full_name}
                  onChange={(e) => setWalkIn({ ...walkIn, full_name: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold uppercase text-slate-600">Phone</label>
                <input
                  type="tel"
                  required
                  placeholder="017XXXXXXXX"
                  value={walkIn.phone}
                  onChange={(e) => setWalkIn({ ...walkIn, phone: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs font-semibold uppercase text-slate-600">Age</label>
                <input
                  type="number"
                  required
                  min={0}
                  max={120}
                  placeholder="e.g., 65"
                  value={walkIn.age}
                  onChange={(e) => setWalkIn({ ...walkIn, age: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold uppercase text-slate-600">Gender</label>
                <select
                  value={walkIn.gender}
                  onChange={(e) => setWalkIn({ ...walkIn, gender: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
                >
                  <option value="MALE">Male</option>
                  <option value="FEMALE">Female</option>
                  <option value="OTHER">Other</option>
                </select>
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold uppercase text-slate-600">
                Affected Eye &amp; Triage Notes
              </label>
              <div className="mb-2 grid grid-cols-4 gap-1.5">
                {[
                  { code: "OU", label: "OU (Both)" },
                  { code: "OD", label: "OD (Right)" },
                  { code: "OS", label: "OS (Left)" },
                  { code: "NONE", label: "General" },
                ].map((s) => (
                  <button
                    key={s.code}
                    type="button"
                    onClick={() => setWalkIn({ ...walkIn, eye_side: s.code })}
                    className={`rounded-lg border px-2 py-1 text-xs font-semibold ${
                      walkIn.eye_side === s.code
                        ? "border-sky-600 bg-sky-50 text-sky-800"
                        : "border-slate-200 bg-white text-slate-600"
                    }`}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
              <div className="mb-2 flex flex-wrap gap-1">
                {TRIAGE_PRESETS.map((p) => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => setWalkIn({ ...walkIn, notes: p })}
                    className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-600 hover:border-sky-300 hover:text-sky-800"
                  >
                    + {p}
                  </button>
                ))}
              </div>
              <input
                type="text"
                placeholder="Eye symptoms / triage notes"
                value={walkIn.notes}
                onChange={(e) => setWalkIn({ ...walkIn, notes: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
              />
            </div>

            <button
              type="submit"
              disabled={submitting || !selectedDoctorId}
              className={`w-full rounded-xl px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition disabled:opacity-50 ${
                walkIn.visit_type === "EMERGENCY"
                  ? "bg-rose-600 hover:bg-rose-700"
                  : "bg-slate-900 hover:bg-slate-800"
              }`}
            >
              {submitting ? "Issuing Token..." : "Issue OPD Queue Token"}
            </button>
          </form>
        </div>

        {/* Appointments Check-In & Skipped Re-queue */}
        <div className="space-y-6 lg:col-span-7">
          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-bold text-slate-900">Appointments Desk</h2>
                <p className="text-xs text-slate-500">Check in arriving patients into the live queue.</p>
              </div>
              <input
                type="text"
                placeholder="Search phone, name, code..."
                value={phoneFilter}
                onChange={(e) => setPhoneFilter(e.target.value)}
                className="rounded-xl border border-slate-300 px-3 py-1.5 text-sm focus:border-sky-500 focus:outline-none"
              />
            </div>

            <div className="max-h-80 overflow-y-auto divide-y divide-slate-100">
              {filteredAppointments.length === 0 ? (
                <p className="py-8 text-center text-sm text-slate-400">No appointments matching filter.</p>
              ) : (
                filteredAppointments.map((appt) => (
                  <div
                    key={appt.id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-slate-900">{appt.patient_name}</span>
                        <span className="text-xs text-slate-500">({appt.patient_phone})</span>
                        <StatusBadge status={appt.status} />
                      </div>
                      <p className="mt-0.5 text-xs text-slate-500">
                        {appt.booking_code} · {appt.doctor_name} · {appt.appointment_date} @{" "}
                        {appt.slot_time.slice(0, 5)}
                      </p>
                    </div>
                    {appt.status === "BOOKED" && (
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => handleCheckIn(appt.id)}
                          className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                        >
                          Check In
                        </button>
                        <button
                          onClick={() => handleCancelAppt(appt.id)}
                          title="Cancel appointment"
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                        >
                          <XCircle className="h-3.5 w-3.5" />
                          Cancel
                        </button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Skipped Tokens Re-queue */}
          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <h3 className="mb-3 text-base font-bold text-slate-900">
              Pupil Dilation Hold &amp; Skipped Tokens ({skippedTokens.length})
            </h3>
            {skippedTokens.length === 0 ? (
              <p className="text-xs text-slate-400">
                No dilated or skipped patients waiting for re-queue.
              </p>
            ) : (
              <div className="space-y-2.5">
                {skippedTokens.map((tok) => (
                  <div
                    key={tok.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-2.5"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-bold text-slate-900">{tok.token_code}</span>
                        <span className="text-sm font-medium text-slate-700">{tok.patient_name}</span>
                        <StageBadge stage={tok.queue_stage} />
                        <PriorityBadges visitType={tok.visit_type} isSenior={tok.is_senior} />
                      </div>
                      <p className="text-xs text-slate-500">
                        {tok.doctor_name} · {tok.notes || "Skipped earlier"}
                      </p>
                    </div>
                    <button
                      onClick={() => handleRequeue(tok.id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Re-queue
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
