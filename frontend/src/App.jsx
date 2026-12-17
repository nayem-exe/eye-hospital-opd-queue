import React, { useCallback, useEffect, useState } from "react";
import {
  Eye,
  CalendarPlus,
  ClipboardList,
  RefreshCw,
  Stethoscope,
  Tv,
  Wifi,
  WifiOff,
} from "lucide-react";
import { api } from "./api";
import PatientBookingTab from "./components/PatientBookingTab";
import ReceptionDeskTab from "./components/ReceptionDeskTab";
import DoctorConsoleTab from "./components/DoctorConsoleTab";
import WaitingRoomBoardTab from "./components/WaitingRoomBoardTab";

const TABS = [
  { id: "patient", label: "Patient Booking", icon: CalendarPlus },
  { id: "reception", label: "Reception Desk", icon: ClipboardList },
  { id: "doctor", label: "Doctor Console", icon: Stethoscope },
  { id: "board", label: "Waiting-Room TV Board", icon: Tv },
];

export default function App() {
  const [activeTab, setActiveTab] = useState("board");
  const [doctors, setDoctors] = useState([]);
  const [appointments, setAppointments] = useState([]);
  const [board, setBoard] = useState(null);
  const [health, setHealth] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [lastSynced, setLastSynced] = useState(null);

  const fetchAll = useCallback(async () => {
    try {
      const [healthData, docsData, apptsData, boardData] = await Promise.all([
        api.getHealth(),
        api.getDoctors(),
        api.getAppointments(),
        api.getQueueBoard(),
      ]);
      setHealth(healthData);
      setDoctors(docsData);
      setAppointments(apptsData);
      setBoard(boardData);
      setLoadError("");
      setLastSynced(new Date().toLocaleTimeString());
    } catch (err) {
      setLoadError(err.message || "Unable to reach FastAPI backend.");
    }
  }, []);

  useEffect(() => {
    fetchAll();
    const interval = setInterval(fetchAll, 5000);
    return () => clearInterval(interval);
  }, [fetchAll]);

  return (
    <div className="min-h-screen bg-slate-100">
      {/* Top Navbar */}
      <header className="border-b border-slate-200 bg-white shadow-xs">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-sky-600 text-white shadow-sm">
              <Eye className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-extrabold tracking-tight text-slate-900 sm:text-lg">
                VisionCare Eye Hospital — OPD &amp; Queue System
              </h1>
              <p className="text-xs text-slate-500">
                Ophthalmology Clinics · Refraction · Priority Triage · Live 5s Sync
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ${
                health?.database === "connected"
                  ? "bg-emerald-50 text-emerald-700"
                  : "bg-amber-50 text-amber-800"
              }`}
            >
              {health?.database === "connected" ? (
                <Wifi className="h-3.5 w-3.5" />
              ) : (
                <WifiOff className="h-3.5 w-3.5" />
              )}
              {health?.database === "connected"
                ? `DB Connected${lastSynced ? ` · ${lastSynced}` : ""}`
                : "Backend / MySQL Offline"}
            </span>

            <button
              onClick={fetchAll}
              title="Refresh now"
              className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
          </div>
        </div>

        {/* Role Switcher Tabs */}
        <div className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 sm:px-6">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-4 py-3 text-sm font-semibold transition ${
                  active
                    ? "border-sky-600 text-sky-700"
                    : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {loadError && (
          <div className="mb-5 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
            <strong>Connection Warning:</strong> {loadError} — Make sure FastAPI is running on port
            8000 and MySQL is initialized.
          </div>
        )}

        {activeTab === "patient" && (
          <PatientBookingTab doctors={doctors} onDataChanged={fetchAll} />
        )}
        {activeTab === "reception" && (
          <ReceptionDeskTab
            doctors={doctors}
            appointments={appointments}
            board={board}
            onDataChanged={fetchAll}
          />
        )}
        {activeTab === "doctor" && (
          <DoctorConsoleTab doctors={doctors} board={board} onDataChanged={fetchAll} />
        )}
        {activeTab === "board" && <WaitingRoomBoardTab doctors={doctors} board={board} />}
      </main>
    </div>
  );
}
