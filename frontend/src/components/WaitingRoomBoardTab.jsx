import React, { useState } from "react";
import { Tv, Volume2, Users, Clock } from "lucide-react";
import { PriorityBadges, StageBadge } from "./PriorityBadge";

export default function WaitingRoomBoardTab({ doctors, board }) {
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [stageFilter, setStageFilter] = useState("");

  const departments = Array.from(new Set(doctors.map((d) => d.department)));

  const calling = (board?.calling || []).filter(
    (t) =>
      (!departmentFilter || t.department === departmentFilter) &&
      (!stageFilter || t.queue_stage === stageFilter)
  );
  const waiting = (board?.waiting || []).filter(
    (t) =>
      (!departmentFilter || t.department === departmentFilter) &&
      (!stageFilter || t.queue_stage === stageFilter)
  );

  return (
    <div className="rounded-3xl bg-slate-950 p-6 text-white shadow-xl sm:p-8">
      {/* Header & Department Filter */}
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-5">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-emerald-500/20 text-emerald-400">
            <Tv className="h-6 w-6" />
          </div>
          <div>
            <h2 className="text-xl font-extrabold tracking-tight">
              VisionCare Eye Hospital — Waiting-Room Display
            </h2>
            <p className="text-xs text-slate-400">
              Auto-refreshes every 5s · Stage 1: Optometry Workup → Stage 2: Specialist Doctor
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {[
            { id: "", label: "All Stages" },
            { id: "OPTOMETRY", label: "Stage 1 · Optometry" },
            { id: "DOCTOR", label: "Stage 2 · Doctors" },
          ].map((st) => (
            <button
              key={st.id || "all-stages"}
              onClick={() => setStageFilter(st.id)}
              className={`rounded-full px-3 py-1.5 text-xs font-bold transition ${
                stageFilter === st.id
                  ? "bg-violet-500 text-white"
                  : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              {st.label}
            </button>
          ))}
        </div>
      </div>

      {/* Clinic Filter Pills */}
      <div className="mb-5 flex flex-wrap gap-2">
        <button
          onClick={() => setDepartmentFilter("")}
          className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
            departmentFilter === ""
              ? "bg-sky-500 text-white"
              : "bg-slate-800 text-slate-300 hover:bg-slate-700"
          }`}
        >
          All Clinics
        </button>
        {departments.map((dept) => (
          <button
            key={dept}
            onClick={() => setDepartmentFilter(dept)}
            className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
              departmentFilter === dept
                ? "bg-sky-500 text-white"
                : "bg-slate-800 text-slate-300 hover:bg-slate-700"
            }`}
          >
            {dept}
          </button>
        ))}
      </div>

      {/* Summary Strip */}
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-2xl bg-slate-900 p-4 border border-slate-800">
          <p className="text-xs text-slate-400">Now Calling</p>
          <p className="mt-1 text-2xl font-black text-emerald-400">{calling.length}</p>
        </div>
        <div className="rounded-2xl bg-slate-900 p-4 border border-slate-800">
          <p className="text-xs text-slate-400">Patients Waiting</p>
          <p className="mt-1 text-2xl font-black text-sky-400">{waiting.length}</p>
        </div>
        <div className="rounded-2xl bg-slate-900 p-4 border border-slate-800">
          <p className="text-xs text-slate-400">Completed Today</p>
          <p className="mt-1 text-2xl font-black text-slate-200">
            {board?.summary?.total_completed ?? 0}
          </p>
        </div>
        <div className="rounded-2xl bg-slate-900 p-4 border border-slate-800">
          <p className="text-xs text-slate-400">Dilation Hold / Skipped</p>
          <p className="mt-1 text-2xl font-black text-amber-400">
            {board?.summary?.total_skipped ?? 0}
          </p>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        {/* NOW CALLING */}
        <div className="lg:col-span-5 space-y-4">
          <div className="flex items-center gap-2 text-sm font-bold uppercase tracking-wider text-emerald-400">
            <Volume2 className="h-4 w-4 animate-pulse" />
            Now Calling to Room
          </div>

          {calling.length === 0 ? (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
              No tokens currently being called.
            </div>
          ) : (
            calling.map((tok) => (
              <div
                key={tok.id}
                className="rounded-2xl border-2 border-emerald-500/70 bg-gradient-to-br from-emerald-950/80 to-slate-900 p-5 shadow-lg"
              >
                <div className="flex items-center justify-between">
                  <span className="text-4xl font-black tracking-tight text-emerald-300">
                    {tok.token_code}
                  </span>
                  <span className="rounded-xl bg-emerald-500 px-3 py-1.5 text-sm font-extrabold text-slate-950">
                    {tok.room_number}
                  </span>
                </div>
                <p className="mt-2 text-lg font-bold text-white">{tok.patient_name}</p>
                <p className="text-xs text-slate-300">
                  {tok.doctor_name} · {tok.department}
                </p>
                {tok.queue_stage === "OPTOMETRY" && tok.target_doctor_name && (
                  <p className="mt-1 text-xs font-semibold text-violet-300">
                    Then → {tok.target_doctor_name} ({tok.target_room_number})
                  </p>
                )}
                <div className="mt-3 flex flex-wrap items-center gap-1.5">
                  <StageBadge stage={tok.queue_stage} dark />
                  <PriorityBadges
                    visitType={tok.visit_type}
                    isSenior={tok.is_senior}
                    priority={tok.priority}
                    dark
                  />
                </div>
              </div>
            ))
          )}
        </div>

        {/* UPCOMING WAITING QUEUE */}
        <div className="lg:col-span-7 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-bold uppercase tracking-wider text-sky-400">
              <Users className="h-4 w-4" />
              Upcoming Queue
            </div>
            <span className="text-xs text-slate-400">Ordered by priority &amp; arrival</span>
          </div>

          {waiting.length === 0 ? (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
              Waiting room queue is clear.
            </div>
          ) : (
            <div className="space-y-2.5">
              {waiting.map((tok) => (
                <div
                  key={tok.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900 px-4 py-3.5"
                >
                  <div className="flex items-center gap-4">
                    <span className="min-w-[84px] text-xl font-black text-white">
                      {tok.token_code}
                    </span>
                    <div>
                      <p className="text-sm font-bold text-slate-100">{tok.patient_name}</p>
                      <p className="text-xs text-slate-400">
                        {tok.doctor_name} · {tok.room_number}
                        {tok.queue_stage === "OPTOMETRY" && tok.target_doctor_name
                          ? ` · Next → ${tok.target_doctor_name}`
                          : ""}
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <StageBadge stage={tok.queue_stage} dark />
                    <PriorityBadges
                      visitType={tok.visit_type}
                      isSenior={tok.is_senior}
                      priority={tok.priority}
                      dark
                    />
                    <div className="flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-xs font-semibold text-sky-300">
                      <Clock className="h-3.5 w-3.5" />
                      {tok.estimated_wait_mins === 0
                        ? "Next up"
                        : `~${tok.estimated_wait_mins} min`}
                    </div>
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
