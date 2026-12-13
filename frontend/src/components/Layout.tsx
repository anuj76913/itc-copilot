import type { ReactNode } from "react";
import { NavLink, Outlet } from "react-router-dom";

import { signOut } from "../api/auth";
import { SIGNED_OUT_EVENT } from "../api/client";
import { BackendStatus } from "./BackendStatus";
import { useSession } from "./Session";
import { SummaryPanel } from "./SummaryPanel";

/** 20px line icons (stroke follows the text colour). */
function Icon({ children }: { children: ReactNode }) {
  return (
    <svg
      className="nav-link__icon"
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

const ICONS: Record<string, ReactNode> = {
  "/": (
    <Icon>
      <path d="M12 16V4m0 0-4 4m4-4 4 4" />
      <path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
    </Icon>
  ),
  "/reconciliation": (
    <Icon>
      <path d="M9 6h11M9 12h11M9 18h11" />
      <path d="m3 6 1.5 1.5L7 5M3 12l1.5 1.5L7 11M3 18l1.5 1.5L7 17" />
    </Icon>
  ),
  "/insights": (
    <Icon>
      <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
    </Icon>
  ),
  "/settings": (
    <Icon>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1 7 17M17 7l2.1-2.1" />
    </Icon>
  ),
};

const NAV = [
  { to: "/", label: "Import", end: true },
  { to: "/reconciliation", label: "Reconciliation", end: false },
  { to: "/settings", label: "Settings", end: false },
];

export function Layout() {
  const me = useSession();
  const items = [...NAV];
  if (me?.role === "ADMIN") items.splice(2, 0, { to: "/insights", label: "Insights", end: false });
  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand__mark" aria-hidden="true">
            IC
          </span>
          <span className="header__brand">ITC Copilot</span>
        </div>
        <nav className="header__nav" aria-label="Main">
          {items.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => (isActive ? "nav-link nav-link--active" : "nav-link")}
            >
              {ICONS[item.to]}
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar__bottom">
          {me?.auth_enabled && (
            <div className="header__user">
              <span>
                {me.name} · {me.organisation}
              </span>
              <button
                type="button"
                className="link header__signout"
                onClick={() => {
                  void signOut()
                    .catch(() => {})
                    .finally(() => window.dispatchEvent(new CustomEvent(SIGNED_OUT_EVENT)));
                }}
              >
                Sign out
              </button>
            </div>
          )}
          <footer className="footer">
            <BackendStatus />
          </footer>
        </div>
      </aside>
      <div className="content">
        <SummaryPanel />
        <main className="main">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
