import { Navigate, Route, Routes } from "react-router-dom";
import { AppLayout } from "../components/layout/AppLayout";
import { AuditPage } from "../features/audit/AuditPage";
import { useAuth } from "../features/auth/AuthContext";
import { LoginPage } from "../features/auth/LoginPage";
import { CustomersPage } from "../features/customers/CustomersPage";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { DispatchPage } from "../features/dispatch/DispatchPage";
import { DriversPage } from "../features/drivers/DriversPage";
import { ExceptionsPage } from "../features/exceptions/ExceptionsPage";
import { ShipmentDetailPage } from "../features/shipments/ShipmentDetailPage";
import { ShipmentsPage } from "../features/shipments/ShipmentsPage";
import { UsersPage } from "../features/users/UsersPage";
import { VehiclesPage } from "../features/vehicles/VehiclesPage";
import type { UserRole } from "../types/api";

function RequireAuth({
  allowedRoles,
  children,
}: {
  allowedRoles?: UserRole[];
  children: JSX.Element;
}) {
  const { user, loading } = useAuth();

  if (loading) {
    return <div className="content">Restoring session...</div>;
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return <Navigate to="/dashboard" replace />;
  }
  return children;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        path="/"
        element={
          <RequireAuth>
            <AppLayout />
          </RequireAuth>
        }
      >
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="shipments" element={<ShipmentsPage />} />
        <Route path="shipments/:shipmentId" element={<ShipmentDetailPage />} />
        <Route
          path="dispatch"
          element={
            <RequireAuth allowedRoles={["ADMIN", "DISPATCHER"]}>
              <DispatchPage />
            </RequireAuth>
          }
        />
        <Route
          path="exceptions"
          element={
            <RequireAuth allowedRoles={["ADMIN", "DISPATCHER"]}>
              <ExceptionsPage />
            </RequireAuth>
          }
        />
        <Route
          path="drivers"
          element={
            <RequireAuth allowedRoles={["ADMIN", "DISPATCHER"]}>
              <DriversPage />
            </RequireAuth>
          }
        />
        <Route
          path="vehicles"
          element={
            <RequireAuth allowedRoles={["ADMIN", "DISPATCHER"]}>
              <VehiclesPage />
            </RequireAuth>
          }
        />
        <Route
          path="customers"
          element={
            <RequireAuth allowedRoles={["ADMIN", "DISPATCHER"]}>
              <CustomersPage />
            </RequireAuth>
          }
        />
        <Route
          path="users"
          element={
            <RequireAuth allowedRoles={["ADMIN"]}>
              <UsersPage />
            </RequireAuth>
          }
        />
        <Route
          path="audit-logs"
          element={
            <RequireAuth allowedRoles={["ADMIN", "DISPATCHER"]}>
              <AuditPage />
            </RequireAuth>
          }
        />
      </Route>
      <Route path="*" element={<Navigate to="/dashboard" replace />} />
    </Routes>
  );
}
