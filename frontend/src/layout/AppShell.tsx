import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

import { ROLE_LABELS, type Role } from "../api/auth";
import { useAuth } from "../auth/AuthContext";
import { Menu } from "../ui/Menu";

const NAV: { to: string; label: string; role: Role }[] = [
  { to: "/", label: "Home", role: "viewer" },
  { to: "/dashboards", label: "Dashboards", role: "viewer" },
  { to: "/charts", label: "Charts", role: "viewer" },
  { to: "/explore", label: "Explore", role: "analyst" },
  { to: "/metrics", label: "Metrics", role: "viewer" },
  { to: "/changes", label: "Changes", role: "analyst" },
  { to: "/admin", label: "Admin", role: "admin" },
];

export function AppShell() {
  const auth = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const main = useRef<HTMLElement>(null);
  const lastPath = useRef(location.pathname);

  useEffect(() => {
    if (lastPath.current === location.pathname) return;
    lastPath.current = location.pathname;
    main.current?.focus();
  }, [location.pathname]);

  const user = auth.user;
  const local = auth.config?.mode === "local";
  const signOut = () => {
    auth.signOut();
    navigate("/sign-in");
  };

  return (
    <div className="app">
      <a className="skip-link" href="#main">Skip to main content</a>
      <header className="topbar">
        <NavLink to="/" className="brand" aria-label="Caliper home">
          <span aria-hidden="true" className="brand-mark">◧</span> Caliper
        </NavLink>
        <div className="topbar-right">
          {user && (
            <Menu
              label={`Account: ${user.display_name}, ${ROLE_LABELS[user.role]}`}
              trigger={<><span className="avatar" aria-hidden="true">{user.display_name.slice(0, 1).toUpperCase()}</span> {user.display_name} <span className="badge">{ROLE_LABELS[user.role]}</span></>}
              header={<><strong>{user.display_name}</strong><br /><span className="hint">Role: {ROLE_LABELS[user.role]} · {user.tenant_id}</span></>}
              items={[
                ...(local ? [{ label: "Switch persona", onSelect: signOut }] : []),
                { label: "Sign out", onSelect: signOut },
              ]}
            />
          )}
        </div>
      </header>
      <div className="app-body">
        <nav className="sidenav" aria-label="Main">
          <ul>
            {NAV.filter((item) => auth.can(item.role)).map((item) => (
              <li key={item.to}>
                <NavLink to={item.to} end={item.to === "/"}>{item.label}</NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <main id="main" ref={main} tabIndex={-1} className="main">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
