import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import { listDrivers } from "../../api/drivers";
import { listExceptions } from "../../api/exceptions";
import { listShipments } from "../../api/shipments";
import { listVehicles } from "../../api/vehicles";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { Driver, Shipment, ShipmentException, Vehicle } from "../../types/api";
import { useAuth } from "../auth/AuthContext";

export function DashboardPage() {
  const { user } = useAuth();
  const [shipments, setShipments] = useState<Shipment[]>([]);
  const [exceptions, setExceptions] = useState<ShipmentException[]>([]);
  const [drivers, setDrivers] = useState<Driver[]>([]);
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    let active = true;
    setLoading(true);
    setError(null);

    const load = async () => {
      try {
        if (user.role === "DRIVER") {
          const myShipments = await listShipments({ limit: 100 });
          if (active) setShipments(myShipments);
        } else {
          const [shp, exc, drv, veh] = await Promise.all([
            listShipments({ limit: 100 }),
            listExceptions({ status: "OPEN", limit: 100 }),
            listDrivers({ limit: 100 }),
            listVehicles({ limit: 100 }),
          ]);
          if (active) {
            setShipments(shp);
            setExceptions(exc);
            setDrivers(drv);
            setVehicles(veh);
          }
        }
      } catch (err) {
        if (active) {
          setError(err instanceof ApiError ? err.detail : "Failed to load dashboard.");
        }
      } finally {
        if (active) setLoading(false);
      }
    };
    void load();
    return () => {
      active = false;
    };
  }, [user]);

  if (!user) return null;

  const readyCount = shipments.filter((s) => s.status === "READY_FOR_DISPATCH").length;
  const assignedCount = shipments.filter((s) => s.status === "ASSIGNED").length;
  const inTransitCount = shipments.filter((s) =>
    ["PICKED_UP", "IN_TRANSIT", "OUT_FOR_DELIVERY"].includes(s.status),
  ).length;
  const deliveredCount = shipments.filter((s) => s.status === "DELIVERED").length;
  const failedCount = shipments.filter((s) => s.status === "DELIVERY_FAILED").length;

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">
          {user.role === "DRIVER" ? "My Assigned Shipments" : "Operations Dashboard"}
        </h1>
        {user.role !== "DRIVER" && (
          <div className="actions-row">
            <Link to="/shipments" className="btn btn-primary">
              Manage Shipments
            </Link>
            <Link to="/dispatch" className="btn btn-secondary">
              Open Dispatch
            </Link>
          </div>
        )}
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {loading ? (
        <div className="card">Loading operational summary...</div>
      ) : user.role === "DRIVER" ? (
        <div className="card">
          <h3>Active Assignments ({shipments.length})</h3>
          {shipments.length === 0 ? (
            <p className="muted">You have no active assigned shipments.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Reference</th>
                    <th>Status</th>
                    <th>Origin</th>
                    <th>Destination</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {shipments.map((s) => (
                    <tr key={s.id}>
                      <td className="mono">{s.reference_number}</td>
                      <td>
                        <StatusBadge status={s.status} />
                      </td>
                      <td>{s.origin_address}</td>
                      <td>{s.destination_address}</td>
                      <td>
                        <Link to={`/shipments/${s.id}`} className="btn btn-primary btn-sm">
                          Track & Update
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : (
        <>
          <p className="muted" style={{ marginTop: 0 }}>
            Summary derived from the latest 100 organization records per resource.
          </p>
          <div className="stats-grid">
            <div className="stat-card">
              <div className="stat-label">Total Shipments</div>
              <div className="stat-value">{shipments.length}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Ready for Dispatch</div>
              <div className="stat-value">{readyCount}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Assigned</div>
              <div className="stat-value">{assignedCount}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">In Transit</div>
              <div className="stat-value">{inTransitCount}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Delivered</div>
              <div className="stat-value">{deliveredCount}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Failed Deliveries</div>
              <div className="stat-value">{failedCount}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Open Exceptions</div>
              <div className="stat-value">{exceptions.length}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Active Drivers / Vehicles</div>
              <div className="stat-value">
                {drivers.filter((d) => d.employment_status === "ACTIVE").length} /{" "}
                {vehicles.filter((v) => v.operational_status === "ACTIVE").length}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
