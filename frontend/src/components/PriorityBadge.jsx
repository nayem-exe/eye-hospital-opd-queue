import React from "react";

const VISIT_STYLES = {
  EMERGENCY: "bg-rose-100 text-rose-800 border-rose-300",
  APPOINTMENT: "bg-sky-100 text-sky-800 border-sky-300",
  WALK_IN: "bg-slate-100 text-slate-700 border-slate-300",
};

const STATUS_STYLES = {
  CALLING: "bg-emerald-100 text-emerald-800 border-emerald-300",
  WAITING: "bg-indigo-50 text-indigo-700 border-indigo-200",
  SKIPPED: "bg-amber-100 text-amber-800 border-amber-300",
  COMPLETED: "bg-slate-100 text-slate-600 border-slate-300",
  BOOKED: "bg-blue-50 text-blue-700 border-blue-200",
  CHECKED_IN: "bg-emerald-50 text-emerald-700 border-emerald-200",
  CANCELLED: "bg-rose-50 text-rose-700 border-rose-200",
  NO_SHOW: "bg-slate-100 text-slate-600 border-slate-300",
};

export function PriorityBadges({ visitType, isSenior, priority, dark = false }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span
        className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-semibold tracking-wide ${
          VISIT_STYLES[visitType] || VISIT_STYLES.WALK_IN
        }`}
      >
        {visitType === "WALK_IN" ? "WALK-IN" : visitType}
      </span>
      {isSenior && (
        <span className="inline-flex items-center rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-900">
          SENIOR 60+
        </span>
      )}
      {priority !== undefined && (
        <span
          className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ${
            dark ? "bg-slate-800 text-slate-300" : "bg-slate-100 text-slate-600"
          }`}
        >
          P{priority}
        </span>
      )}
    </div>
  );
}

export function StatusBadge({ status }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
        STATUS_STYLES[status] || "bg-slate-100 text-slate-700 border-slate-200"
      }`}
    >
      {status}
    </span>
  );
}

export function StageBadge({ stage, dark = false }) {
  const isOptom = stage === "OPTOMETRY";
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-bold tracking-wide ${
        isOptom
          ? dark
            ? "border-violet-500/50 bg-violet-500/20 text-violet-200"
            : "border-violet-200 bg-violet-50 text-violet-800"
          : dark
            ? "border-cyan-500/50 bg-cyan-500/20 text-cyan-200"
            : "border-cyan-200 bg-cyan-50 text-cyan-800"
      }`}
    >
      {isOptom ? "STAGE 1 · OPTOMETRY" : "STAGE 2 · DOCTOR"}
    </span>
  );
}
