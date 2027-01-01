import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import { listDrivers } from "../../api/drivers";
import { assignShipment, listShipments, releaseShipment } from "../../api/shipments";
import { listVehicles } from "../../api/vehicles";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { Driver, Shipment, Vehicle } from "../../types/api";

export function DispatchPage() {
  const [readyShipments, setReadyShipments] = useState<Shipment[]>([]);
  const [assignedShipments, setAssignedShipments] = useState<Shipment[]>([]);
  const [drivers, setDrivers] = useState<Driver[]>([]);
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [selectedShipmentId, setSelectedShipmentId] = useState("");
  const [selectedDriverId, setSelectedDriverId] = useState("");
  const [selectedVehicleId, setSelectedVehicleId] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [releasingId, setReleasingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ready, assigned, drv, veh] = await Promise.all([
        listShipments({ status: "READY_FOR_DISPATCH", limit: 100 }),
        listShipments({ status: "ASSIGNED", limit: 100 }),
        listDrivers({ employment_status: "ACTIVE", limit: 100 }),
        listVehicles({ operational_status: "ACTIVE", limit: 100 }),
      ]);
      setReadyShipments(ready);
      setAssignedShipments(assigned);
      setDrivers(drv);
      setVehicles(veh);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load dispatch data.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleAssign(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    setSubmitting(true);
    try {
      await assignShipment(selectedShipmentId, selectedDriverId, selectedVehicleId);
      setSelectedShipmentId("");
      setSelectedDriverId("");
      setSelectedVehicleId("");
      setSuccess("Shipment dispatched successfully.");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Dispatch failed.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRelease(shipmentId: string) {
    if (!window.confirm("Release this active assignment?")) return;
    setError(null);
    setSuccess(null);
    setReleasingId(shipmentId);
    try {
      await releaseShipment(shipmentId, "Released from dispatch board");
      setSuccess("Assignment released; shipment returned to READY_FOR_DISPATCH.");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to release assignment.");
    } finally {
      setReleasingId(null);
    }
  }

  const eligibleDrivers = drivers.filter((d) => d.user_id !== null);
  const unlinkedCount = drivers.length - eligibleDrivers.length;

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Dispatch Board</h1>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {success && <div className="alert alert-success">{success}</div>}

      <div className="card">
        <h3>Assign Driver & Vehicle</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Backend dispatch validates active assignment availability, linked DRIVER account status, capacity, and concurrency locks authoritatively.
          {unlinkedCount > 0 && ` (${unlinkedCount} active driver(s) are unlinked and excluded from dispatch.)`}
        </p>
        <form onSubmit={handleAssign} className="form-grid">
          <div className="field">
            <label htmlFor="disp-shp">Shipment (READY_FOR_DISPATCH)</label>
            <select
              id="disp-shp"
              value={selectedShipmentId}
              onChange={(e) => setSelectedShipmentId(e.target.value)}
              required
            >
              <option value="">Select shipment...</option>
              {readyShipments.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.reference_number} ({s.weight_kg ? `${s.weight_kg} kg` : "no weight"})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="disp-drv">Driver (ACTIVE employment)</label>
            <select
              id="disp-drv"
              value={selectedDriverId}
              onChange={(e) => setSelectedDriverId(e.target.value)}
              required
            >
              <option value="">Select linked driver...</option>
              {eligibleDrivers.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.full_name} ({d.license_number})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="disp-veh">Vehicle (ACTIVE operational)</label>
            <select
              id="disp-veh"
              value={selectedVehicleId}
              onChange={(e) => setSelectedVehicleId(e.target.value)}
              required
            >
              <option value="">Select vehicle...</option>
              {vehicles.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.registration_number} ({v.capacity_kg ? `${v.capacity_kg} kg` : "no cap"})
                </option>
              ))}
            </select>
          </div>
          <div className="field" style={{ justifyContent: "flex-end" }}>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? "Dispatching..." : "Dispatch Shipment"}
            </button>
          </div>
        </form>
      </div>

      <div className="card">
        <h3>Currently Assigned Shipments ({assignedShipments.length})</h3>
        {loading ? (
          <p className="muted">Loading dispatch board...</p>
        ) : assignedShipments.length === 0 ? (
          <p className="muted">No shipments currently in ASSIGNED status.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Reference</th>
                  <th>Status</th>
                  <th>Origin</th>
                  <th>Destination</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {assignedShipments.map((s) => (
                  <tr key={s.id}>
                    <td className="mono">{s.reference_number}</td>
                    <td>
                      <StatusBadge status={s.status} />
                    </td>
                    <td>{s.origin_address}</td>
                    <td>{s.destination_address}</td>
                    <td>
                      <div className="actions-row">
                        <Link to={`/shipments/${s.id}`} className="btn btn-secondary btn-sm">
                          Details
                        </Link>
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          disabled={releasingId === s.id}
                          onClick={() => void handleRelease(s.id)}
                        >
                          {releasingId === s.id ? "Releasing..." : "Release"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
