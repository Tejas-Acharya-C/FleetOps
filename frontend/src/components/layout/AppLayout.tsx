import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../../features/auth/AuthContext";
import type { UserRole } from "../../types/api";

interface NavItem {
  to: string;
  label: string;
  roles: UserRole[];
}

const NAV_ITEMS: NavItem[] = [
  { to: "/dashboard", label: "Dashboard", roles: ["ADMIN", "DISPATCHER", "DRIVER"] },
  { to: "/shipments", label: "Shipments", roles: ["ADMIN", "DISPATCHER", "DRIVER"] },
  { to: "/dispatch", label: "Dispatch", roles: ["ADMIN", "DISPATCHER"] },
  { to: "/exceptions", label: "Exceptions", roles: ["ADMIN", "DISPATCHER"] },
  { to: "/drivers", label: "Drivers", roles: ["ADMIN", "DISPATCHER"] },
  { to: "/vehicles", label: "Vehicles", roles: ["ADMIN", "DISPATCHER"] },
  { to: "/customers", label: "Customers", roles: ["ADMIN", "DISPATCHER"] },
  { to: "/users", label: "Users", roles: ["ADMIN"] },
  { to: "/audit-logs", label: "Audit History", roles: ["ADMIN", "DISPATCHER"] },
];

export function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [sidebarOpen, setSidebarOpen] = useState(false);

  if (!user) return null;

  const visibleNav = NAV_ITEMS.filter((item) => item.roles.includes(user.role));

  function handleLogout() {
    logout();
    navigate("/login", { replace: true });
  }

  return (
    <div className="app-shell">
      <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
        <div className="sidebar-brand">FleetOps</div>
        <nav className="sidebar-nav">
          {visibleNav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
              onClick={() => setSidebarOpen(false)}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="menu-toggle"
              onClick={() => setSidebarOpen((open) => !open)}
              aria-label="Toggle navigation"
            >
              Menu
            </button>
            <span className="muted">
              Signed in as <strong>{user.full_name}</strong> ({user.role})
            </span>
          </div>
          <button type="button" className="btn btn-secondary btn-sm" onClick={handleLogout}>
            Sign out
          </button>
        </header>

        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
