import React, { useState } from "react";
import { Eye, Megaphone, CheckCircle, SkipForward, Power, AlertCircle, Droplets, ArrowRight } from "lucide-react";
import { api } from "../api";
import { PriorityBadges, StageBadge, StatusBadge } from "./PriorityBadge";

export default function DoctorConsoleTab({ doctors, board, onDataChanged }) {
  const [selectedDoctorId, setSelectedDoctorId] = useState(
    doctors[0]?.id ? String(doctors[0].id) : ""
  );
  const [feedback, setFeedback] = useState({ type: "", message: "" });
  const [workupNotes, setWorkupNotes] = useState("");
  const [busy, setBusy] = useState(false);

  const activeDocId = Number(selectedDoctorId || doctors[0]?.id || 0);
  const activeDoctor = doctors.find((d) => d.id === activeDocId);
  const isOptometrist = activeDoctor?.role === "OPTOMETRIST";
  const optometrists = doctors.filter((d) => d.role === "OPTOMETRIST");
  const specialists = doctors.filter((d) => d.role !== "OPTOMETRIST");

  const currentCalling = (board?.calling || []).find((t) => t.doctor_id === activeDocId);
  const doctorWaiting = (board?.waiting || []).filter((t) => t.doctor_id === activeDocId);

  async function handleCallNext() {
    if (!activeDocId) return;
    setBusy(true);
    setFeedback({ type: "", message: "" });
    try {
      const res = await api.callNextPatient(activeDocId);
      setFeedback({ type: "success", message: res.message });
      onDataChanged?.();
    } catch (err) {
      setFeedback({ type: "error", message: err.message });
    } finally {
      setBusy(false);
    }
  }

  async function handleTokenAction(tokenId, status, notes = null) {
    setBusy(true);
    setFeedback({ type: "", message: "" });
    try {
      const tok = await api.updateTokenStatus(tokenId, status, notes);
      const forwardMsg = tok.forwarded_token
        ? ` Auto-queued to ${tok.forwarded_token.doctor_name} (${tok.forwarded_token.room_number}) as ${tok.forwarded_token.token_code}.`
        : "";
      setFeedback({
        type: "success",
        message: `Token ${tok.token_code} marked as ${tok.status}.${forwardMsg}`,
      });
      if (status === "COMPLETED") setWorkupNotes("");
      onDataChanged?.();
    } catch (err) {
      setFeedback({ type: "error", message: err.message });
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleAvailability() {
    if (!activeDoctor) return;
    setBusy(true);
    setFeedback({ type: "", message: "" });
    try {
      const updated = await api.toggleDoctorAvailability(
        activeDoctor.id,
        !activeDoctor.is_available
      );
      setFeedback({
        type: "success",
        message: `${updated.name} is now ${updated.is_available ? "Available" : "Unavailable"}.`,
      });
      onDataChanged?.();
    } catch (err) {
      setFeedback({ type: "error", message: err.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Top Doctor Controls */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-sky-100 text-sky-700">
            <Eye className="h-6 w-6" />
          </div>
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
              Active Ophthalmology / Optometry Room
            </label>
            <select
              value={activeDocId}
              onChange={(e) => setSelectedDoctorId(e.target.value)}
              className="mt-0.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-bold text-slate-900 focus:border-sky-500 focus:outline-none"
            >
              {optometrists.length > 0 && (
                <optgroup label="Stage 1 · Optometry & Refraction">
                  {optometrists.map((doc) => (
                    <option key={doc.id} value={doc.id}>
                      {doc.name} — {doc.room_number} ({doc.waiting_count} waiting)
                    </option>
                  ))}
                </optgroup>
              )}
              {specialists.length > 0 && (
                <optgroup label="Stage 2 · Specialist Ophthalmologists">
                  {specialists.map((doc) => (
                    <option key={doc.id} value={doc.id}>
                      {doc.name} — {doc.department} ({doc.room_number})
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {activeDoctor && (
            <button
              type="button"
              disabled={busy}
              onClick={handleToggleAvailability}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-xs font-semibold transition ${
                activeDoctor.is_available
                  ? "border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                  : "border-rose-300 bg-rose-50 text-rose-800 hover:bg-rose-100"
              }`}
            >
              <Power className="h-4 w-4" />
              {activeDoctor.is_available ? "Status: Available" : "Status: Off-Duty"}
            </button>
          )}

          <button
            type="button"
            disabled={busy || !activeDocId}
            onClick={handleCallNext}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
          >
            <Megaphone className="h-4 w-4" />
            Call Next Patient ({doctorWaiting.length} waiting)
          </button>
        </div>
      </div>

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
            <CheckCircle className="h-4 w-4 shrink-0" />
          )}
          <span>{feedback.message}</span>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Current Patient in Consultation */}
        <div className="lg:col-span-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-4 text-sm font-bold uppercase tracking-wide text-slate-500">
            Currently Consulting
          </h3>

          {!currentCalling ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-8 text-center">
              <p className="text-sm font-medium text-slate-600">Room is currently free</p>
              <p className="mt-1 text-xs text-slate-400">
                Click &ldquo;Call Next Patient&rdquo; to bring in the highest-priority waiting patient.
              </p>
            </div>
          ) : (
            <div className="rounded-2xl border-2 border-emerald-400 bg-emerald-50/50 p-5">
              <div className="flex items-start justify-between">
                <div>
                  <span className="text-3xl font-black tracking-tight text-slate-900">
                    {currentCalling.token_code}
                  </span>
                  <p className="mt-1 text-lg font-bold text-slate-800">
                    {currentCalling.patient_name}
                  </p>
                  <p className="text-xs text-slate-500">
                    Age {currentCalling.patient_age} · Phone {currentCalling.patient_phone}
                  </p>
                </div>
                <StatusBadge status={currentCalling.status} />
              </div>

              <div className="mt-3 flex flex-wrap items-center gap-2">
                <StageBadge stage={currentCalling.queue_stage} />
                <PriorityBadges
                  visitType={currentCalling.visit_type}
                  isSenior={currentCalling.is_senior}
                  priority={currentCalling.priority}
                />
              </div>

              {currentCalling.queue_stage === "OPTOMETRY" && currentCalling.target_doctor_name && (
                <div className="mt-3 flex items-center gap-1.5 rounded-lg bg-violet-100/80 px-3 py-2 text-xs font-semibold text-violet-900">
                  <ArrowRight className="h-3.5 w-3.5 shrink-0" />
                  Next Specialist: {currentCalling.target_doctor_name} ({currentCalling.target_room_number})
                </div>
              )}

              {currentCalling.notes && (
                <p className="mt-3 rounded-lg bg-white/80 px-3 py-2 text-xs text-slate-600">
                  Note: {currentCalling.notes}
                </p>
              )}

              {isOptometrist && (
                <div className="mt-3">
                  <label className="mb-1 block text-[11px] font-bold uppercase tracking-wide text-slate-600">
                    Optometry Workup Findings (passed to Doctor)
                  </label>
                  <input
                    type="text"
                    placeholder="e.g., VA OD 6/9, OS 6/12, IOP 15 mmHg"
                    value={workupNotes}
                    onChange={(e) => setWorkupNotes(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs focus:border-sky-500 focus:outline-none"
                  />
                </div>
              )}

              <div className="mt-5 flex flex-wrap gap-2">
                <button
                  disabled={busy}
                  onClick={() =>
                    handleTokenAction(
                      currentCalling.id,
                      "COMPLETED",
                      workupNotes.trim() || null
                    )
                  }
                  className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-2.5 text-xs font-bold text-white hover:bg-emerald-700"
                >
                  <CheckCircle className="h-4 w-4" />
                  {currentCalling.queue_stage === "OPTOMETRY" && currentCalling.target_doctor_name
                    ? "Send to Specialist Queue"
                    : "Mark Completed"}
                </button>
                <button
                  disabled={busy}
                  onClick={() =>
                    handleTokenAction(
                      currentCalling.id,
                      "SKIPPED",
                      "Pupil dilation drops instilled — recall in ~20 mins"
                    )
                  }
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-indigo-300 bg-indigo-50 px-3 py-2.5 text-xs font-bold text-indigo-800 hover:bg-indigo-100"
                >
                  <Droplets className="h-4 w-4" />
                  Hold for Dilation
                </button>
                <button
                  disabled={busy}
                  onClick={() => handleTokenAction(currentCalling.id, "SKIPPED", "No-show")}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-amber-300 bg-amber-100 px-3 py-2.5 text-xs font-bold text-amber-900 hover:bg-amber-200"
                >
                  <SkipForward className="h-4 w-4" />
                  Skip
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Ordered Waiting Queue for This Doctor */}
        <div className="lg:col-span-7 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="mb-4 flex items-center justify-between">
            <h3 className="text-sm font-bold uppercase tracking-wide text-slate-500">
              Priority Waiting Queue ({doctorWaiting.length})
            </h3>
            {activeDoctor && (
              <span className="text-xs text-slate-500">
                Completed today: <strong>{activeDoctor.completed_count}</strong> /{" "}
                {activeDoctor.daily_capacity}
              </span>
            )}
          </div>

          {doctorWaiting.length === 0 ? (
            <p className="py-10 text-center text-sm text-slate-400">
              No patients waiting for {activeDoctor?.name || "this doctor"}.
            </p>
          ) : (
            <div className="space-y-3">
              {doctorWaiting.map((tok, index) => (
                <div
                  key={tok.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3"
                >
                  <div className="flex items-center gap-3.5">
                    <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-200 text-xs font-bold text-slate-700">
                      #{index + 1}
                    </span>
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-base font-extrabold text-slate-900">
                          {tok.token_code}
                        </span>
                        <span className="text-sm font-semibold text-slate-800">
                          {tok.patient_name}
                        </span>
                        <span className="text-xs text-slate-500">({tok.patient_age}y)</span>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        <PriorityBadges
                          visitType={tok.visit_type}
                          isSenior={tok.is_senior}
                          priority={tok.priority}
                        />
                        {tok.queue_stage === "OPTOMETRY" && tok.target_doctor_name && (
                          <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[11px] font-semibold text-violet-800">
                            Then → {tok.target_doctor_name}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-2">
                    <span className="text-xs font-medium text-slate-500">
                      Est. {tok.estimated_wait_mins}m
                    </span>
                    <button
                      disabled={busy}
                      onClick={() => handleTokenAction(tok.id, "SKIPPED")}
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                    >
                      Skip
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
